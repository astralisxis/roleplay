import json
from uuid import uuid4

import pytest
from conftest import admin, login

from app import gateway, recall, retrieval, worker


@pytest.fixture
def story(env, monkeypatch):
    client, c, _ = env
    user = login(env)
    c.memory_remote_id = "test"
    c.show_relationships = True
    pool = client.app.state.pool
    with pool.connection() as db:
        db.execute(
            "INSERT INTO ai_models(name,adapter,remote_id,enabled) VALUES('Model','chat_completions','chat',true)"
        )

    def request(method, url, **kwargs):
        result = client.request(method, "/api/v1/" + url, headers=user, **kwargs)
        assert result.status_code == 200, result.text
        return result.json()

    request("POST", "characters", json=dict(name="R", description="D", opening="Intro"))
    request("POST", "chats", json=dict(character_id=1, model_id=1))

    def action(method, url, **kwargs):
        return request(method, "branches/1/" + url, **kwargs)

    def send(text):
        action("POST", "generate", json={"text": text, "key": str(uuid4())})
        assert (
            client.delete(
                "/api/v1/branches/1/messages?clear_memory=true", headers=user
            ).status_code
            == 409
        )
        assert worker.run_one(pool, c)

    def provider(cfg, model, messages):
        if model["remote_id"] == "chat":
            return "answer", {}
        text = json.loads(messages[1]["content"])["messages"][-2]["content"]
        fact = dict(
            key="place", kind="story", content=text, confidence=0.9, importance=4
        )
        return json.dumps(
            dict(
                scene=text,
                summary=text,
                facts=[fact, fact],
                changes={"trust": 2},
                reason="help",
                evidence="shared a map",
            )
        ), {}

    monkeypatch.setattr(gateway, "complete", provider)
    return action, send, pool, c


def test_preferences_and_archive(story, env):
    client = env[0]
    headers = login(env)
    base = "/api/v1/"

    def request(method, path, **kwargs):
        response = client.request(method, base + path, headers=headers, **kwargs)
        assert response.status_code == 200, response.text
        return response.json()

    assert (
        client.patch(
            base + "users/me", headers=headers, json={"generation": {"detail": 8}}
        ).status_code
        == 422
    )
    defaults = {"style": "Dialogue", "detail": 2, "response_length": "short"}
    request("PATCH", "users/me", json={"generation": defaults, "theme": "dark"})
    new = request("POST", "chats/1/branches", json={"model_id": 1, "character_id": 1})
    expected = defaults | {"initiative": 3, "pace": ""}
    assert new["settings"] == expected
    request("PATCH", "users/me", json={"generation": {}})
    old = request("PATCH", "branches/1/settings", json={"pinned": True})
    assert old["settings"] == {
        "initiative": 3,
        "detail": 3,
        "pace": "",
        "style": "",
        "response_length": "normal",
    }
    request("PATCH", "branches/2/settings", json={"title": "Recent"})
    assert request("GET", "chats?limit=1")[0]["id"] == 1
    assert request("GET", "chats?limit=1&offset=1")[0]["settings"] == expected
    assert request("GET", "chats?recent=true&limit=1")[0]["id"] == 2
    request("PATCH", "branches/2/settings", json={"archived": True})
    assert [b["id"] for b in request("GET", "chats?archived=false")] == [1]
    assert [b["id"] for b in request("GET", "chats?archived=true")] == [2]
    request("PATCH", "branches/2/settings", json={"archived": False})
    assert request("GET", "chats?archived=true") == []


def test_generation_policy(story, env):
    from app.management import apply_settings
    from app.preferences import GenerationPolicy

    action, _, pool, config = story
    config.memory_remote_id = ""
    client = env[0]
    user = login(env)
    owner, _ = admin(env)
    path = "/api/v1/admin/settings"
    policy = client.get(path, headers=owner).json()["generation_policy"]
    policy["detail"] = dict(minimum=1, default=3, maximum=2)
    body = dict(generation_policy=policy, reason="Adjust story settings")
    assert client.patch(path, headers=owner, json=body).status_code == 422
    assert (
        client.patch(
            "/api/v1/users/me", headers=user, json={"generation": {"detail": 5}}
        ).status_code
        == 200
    )
    policy["detail"]["default"] = 2
    policy.update(style="Narrative", response_length="short")
    assert client.patch(path, headers=user, json=body).status_code == 403
    assert client.patch(path, headers=owner, json=body).status_code == 200
    config.generation_policy = GenerationPolicy()
    apply_settings(pool, config)
    assert client.get("/api/v1/config").json()["generation_policy"] == policy
    for url, patch in [
        ("users/me", {"generation": {"detail": 3}}),
        ("branches/1/settings", {"detail": 3}),
    ]:
        assert (
            client.patch("/api/v1/" + url, headers=user, json=patch).json()["detail"]
            == "generation_range"
        )
    settings = client.post(
        "/api/v1/chats", headers=user, json=dict(model_id=1, character_id=1)
    ).json()["settings"]
    assert (
        settings["detail"] == 2
        and settings["style"] == "Narrative"
        and settings["response_length"] == "short"
    )
    job = action("POST", "generate", json={"text": "Test", "key": str(uuid4())})
    with pool.connection() as db:
        payload = db.execute(
            "SELECT payload FROM generation_jobs WHERE id=%s", (job["id"],)
        ).fetchone()["payload"]
        assert json.loads(payload["messages"][1]["content"])["settings"]["detail"] == 2
        assert payload["response_length"] == "normal"
        assert (
            db.execute("SELECT settings FROM story_branches WHERE id=1").fetchone()[
                "settings"
            ]["detail"]
            == 3
        )


def test_vector_ranking_invalidation_and_margin(story, monkeypatch, env):
    from conftest import admin

    act, send, pool, config = story
    config.embedding_model = "local-test"
    config.net_usd_per_star = 0.01
    act("POST", "memory", json={"content": "Паруса и волны"})
    for i in range(11):
        act("POST", "memory", json={"content": f"Заметка номер {i} на полях книги"})
    act("POST", "memory", json={"content": "Важное", "pinned": True})
    calls = []

    def vectors(cfg, texts):
        calls.append(texts)
        return [
            [1, 0] if x in ("океан", "Паруса и волны") else [0, 1] for x in texts
        ], {"cost": 0.01}

    captured = []

    def answer(cfg, model, messages):
        captured.append(
            [m["content"] for m in json.loads(messages[1]["content"])["memories"]]
        )
        return "Ответ", {"cost": 0.03}

    monkeypatch.setattr(retrieval, "embed", vectors)
    monkeypatch.setattr(gateway, "complete", answer)
    send("океан")
    assert captured[0][:2] == ["Важное", "Паруса и волны"]
    assert len(captured[0]) == 10
    with pool.connection() as db:
        assert (
            db.execute("SELECT count(*) AS n FROM memory_vectors").fetchone()["n"] == 13
        )
    act("PUT", "memory/1", json={"content": "Берег"})
    act("DELETE", "memory/2")
    with pool.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM memory_vectors WHERE memory_id IN (1,2)"
        ).fetchone()
    send("океан")
    assert calls[1] == ["океан", "Берег"]
    assert "Паруса и волны" not in captured[1]
    owner, _ = admin(env)
    data = env[0].get("/api/v1/admin/analytics?detail=true", headers=owner).json()
    assert float(data["models"][0]["margin_usd"]) == -0.06
    assert float(data["metrics"]["margin_usd"]) == -0.08
    assert float(data["metrics"]["service_cost"]) == 0.02
    assert data["services"][0]["requests"] == 2
    assert sum(r["sessions"] for r in data["series"]) == data["metrics"]["sessions"]


def test_embedding_failure_keeps_response(story, monkeypatch, env):
    from conftest import admin

    act, send, pool, config = story
    config.embedding_model = "test"
    config.net_usd_per_star = 0.01
    act("POST", "memory", json={"content": "Память"})

    def unavailable(*args):
        raise ValueError("invalid_embedding")

    monkeypatch.setattr(retrieval, "embed", unavailable)
    send("Вопрос")
    assert act("GET", "messages")[-1]["content"] == "answer"
    owner, _ = admin(env)
    data = env[0].get("/api/v1/admin/analytics?detail=true", headers=owner).json()
    assert (
        data["models"][0]["margin_usd"] is None
        and data["metrics"]["margin_usd"] is None
    )


def test_checkpoint_and_cleanup(story):
    act, send, pool, c = story
    for text in ["shared a map", "new place"]:
        send(text)
        assert recall.run_one(pool, c)
        assert not recall.run_one(pool, c)
        assert [m["content"] for m in act("GET", "memory")] == [text]
    assert act("GET", "relationships")["levels"] == {"trust": 2}
    act("DELETE", "messages/4")
    assert act("GET", "memory")[0]["content"] == "shared a map"
    act("DELETE", "messages?clear_memory=false")
    assert len(act("GET", "messages")) == 1
    assert len(act("GET", "memory")) == 1
    assert not act("GET", "relationships")["levels"]
    act("DELETE", "messages?clear_memory=true")
    assert act("GET", "memory") == []


def test_memory_final_lease_expired(story, monkeypatch):
    _, send, pool, config = story
    send("shared a map")
    with pool.connection() as db:
        db.execute(
            "UPDATE memory_jobs SET status='running',attempts=3,retry_at=now()-interval '1 minute'"
        )
    monkeypatch.setattr(
        gateway, "complete", lambda *_: pytest.fail("unexpected fourth inference")
    )
    assert not recall.run_one(pool, config)
    with pool.connection() as db:
        assert db.execute("SELECT status,attempts FROM memory_jobs").fetchone() == dict(
            status="failed", attempts=3
        )


def test_stale_memory_job(story, monkeypatch):
    act, send, pool, c = story
    send("shared a map")
    monkeypatch.setattr(gateway, "complete", lambda *_: ("bad-data", {}))
    assert recall.run_one(pool, c)
    with pool.connection() as db, db.transaction():
        assert (
            db.execute("SELECT status FROM memory_jobs").fetchone()["status"]
            == "pending"
        )
        db.execute("UPDATE memory_jobs SET retry_at=now()")
        job, context = recall.claim(db)
    act("DELETE", "messages?clear_memory=true")
    with pool.connection() as db, db.transaction():
        recall.apply(db, job, context, None)
        assert not db.execute("SELECT * FROM branch_summaries").fetchall()
    assert not act("GET", "memory")
