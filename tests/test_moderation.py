import json
from uuid import uuid4

from conftest import admin, login

from app import gateway, moderation


def test_signal_is_audited_and_never_blocks(env, monkeypatch):
    client, config, _ = env
    h = login(env)
    a, _ = admin(env)
    config.moderation_remote_id = "moderate"
    base = "/api/v1/admin/signals"
    client.put(
        "/api/v1/admin/models",
        headers=a,
        json=dict(name="model", remote_id="test", enabled=True),
    )
    client.post(
        "/api/v1/characters",
        headers=h,
        json=dict(name="R", description="D", opening="Start"),
    )
    for i in [1, 2]:
        client.post("/api/v1/chats", headers=h, json=dict(character_id=1, model_id=1))
        r = client.post(
            f"/api/v1/branches/{i}/generate",
            headers=h,
            json={"text": f"branch{i}", "key": str(uuid4())},
        )
        assert r.status_code == 200, r.text
    outputs = iter(
        [
            dict(
                flagged=True,
                risk="high",
                category="Спам",
                explanation="Repeated request",
            ),
            dict(flagged=False),
        ]
    )
    monkeypatch.setattr(gateway, "complete", lambda *_: (json.dumps(next(outputs)), {}))
    pool = client.app.state.pool
    assert moderation.run_one(pool, config) and moderation.run_one(pool, config)
    assert not moderation.run_one(pool, config)
    body = {"reason": "review ticket"}
    assert client.post(base + "/search", headers=h, json=body).status_code == 403
    assert client.post(base + "/search", headers=a, json={}).status_code == 422
    assert not client.post(
        base + "/search", headers=a, json={**body, "risk": "low"}
    ).json()
    (row,) = client.post(base + "/search", headers=a, json=body).json()
    assert row["fragment"] == "branch1"
    criteria = dict(
        reason="combined filters",
        telegram_id=123,
        user_id=row["user_id"],
        character_id=1,
        branch_id=1,
        query="BRANCH1",
        category="Спам",
        risk="high",
    )
    assert client.post(base + "/search", headers=a, json=criteria).json() == [row]
    for field in ("telegram_id", "user_id", "character_id", "branch_id", "query"):
        changed = criteria | {field: "branch2" if field == "query" else 222}
        assert client.post(base + "/search", headers=a, json=changed).json() == []
    with pool.connection() as db:
        searches = db.execute(
            "SELECT target FROM admin_audit_logs WHERE reason='combined filters' AND action='signals.search'"
        ).fetchall()
        assert len(searches) == 6 and all(
            "branch1" not in r["target"].lower() for r in searches
        )
    for status in ("review", "violation"):
        assert (
            client.patch(
                base + "/1", headers=a, json={**body, "status": status}
            ).status_code
            == 200
        )
    r = client.post(base + "/1/context", headers=a, json=body)
    assert [m["content"] for m in r.json()["messages"]] == ["Start", "branch1"]
    assert len(r.json()["decisions"]) == 2
    assert client.get("/api/v1/wallet", headers=h).status_code == 200
    assert not client.post(base + "/search", headers=a, json=body).json()
    with pool.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM admin_audit_logs WHERE action='conversation.view' AND target='1' AND reason='review ticket'"
            ).fetchone()["n"]
            == 2
        )
