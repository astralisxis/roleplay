from uuid import uuid4

from conftest import login

from app import gateway, worker


def test_generation_and_isolation(env, monkeypatch):
    client, c, _ = env
    h = login(env)
    other = login(env, 999)
    pool = client.app.state.pool
    with pool.connection() as db:
        db.execute(
            "INSERT INTO ai_models(name,adapter,remote_id,enabled) VALUES('Test','chat_completions','test',true)"
        )

    def call(url, body):
        return client.post("/api/v1/" + url, headers=h, json=body)

    call("characters", dict(name="One", description="Test", opening="Intro"))
    body = dict(character_id=1, model_id=1)
    assert call("chats", body).status_code == 200
    assert call("chats/1/branches", body).status_code == 200
    assert client.get("/api/v1/branches/1/messages", headers=other).status_code == 404
    call("branches/1/memory", dict(content="secret", pinned=True))
    assert client.get("/api/v1/branches/2/memory", headers=h).json() == []
    captured = []

    def fake(config, model, messages):
        captured.append(str(messages))
        return "answer", {}

    monkeypatch.setattr(gateway, "complete", fake)
    route = "branches/1/generate"

    def spend():
        return client.get("/api/v1/wallet", headers=h).json()["balance"]

    def make(**kw):
        return dict(key=str(uuid4()), **kw)

    def run():
        assert worker.run_one(pool, c)

    first = make(text="hello")
    job = call(route, first).json()
    assert spend() == 2
    assert call(route, first).json()["id"] == job["id"]
    with pool.connection() as db:
        db.execute(
            "UPDATE generation_jobs SET status='running',attempts=1,lease_until=now()-interval '1 second' WHERE id=%s",
            (job["id"],),
        )
    run()
    assert spend() == 1 and "secret" in captured[-1]
    assert call(route, first).json()["status"] == "done"
    with pool.connection() as db:
        assert (
            db.execute(
                "SELECT attempts FROM generation_jobs WHERE id=%s", (job["id"],)
            ).fetchone()["attempts"]
            == 2
        )
    job = call(route, make(kind="retry")).json()
    assert client.delete("/api/v1/" + route + "/" + job["id"], headers=h).json()[
        "cancelled"
    ]
    assert spend() == 1
    monkeypatch.setattr(
        gateway, "complete", lambda *_: (_ for _ in ()).throw(TimeoutError())
    )
    call(route, make(kind="retry"))
    run()
    assert spend() == 1
    monkeypatch.setattr(gateway, "complete", fake)
    call("branches/2/generate", make(text="second"))
    run()
    assert "secret" not in captured[-1] and "hello" not in captured[-1]
    assert spend() == 0
    assert call(route, make(kind="retry")).status_code == 402
    with pool.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM reconciliation WHERE balance<>ledger OR reserved<>held"
            ).fetchone()["n"]
            == 0
        )
