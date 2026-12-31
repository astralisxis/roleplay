import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
from conftest import admin, login
from pydantic import SecretStr

from app import gateway, worker


def test_stream_preview_interruption_and_cost(env, monkeypatch):
    client, config, _ = env
    config.ai_url = "https://example.test/chat"
    config.ai_key = SecretStr("test")
    h = login(env)
    other = login(env, 445)
    owner, _ = admin(env)
    root = "/api/v1/"
    route = root + "branches/1/generate"
    model = dict(
        name="stream",
        remote_id="test",
        enabled=True,
        streaming=True,
        input_per_million=1,
        output_per_million=2,
    )
    assert (
        client.put(root + "admin/models", headers=owner, json=model).status_code == 200
    )
    client.post(
        root + "characters",
        headers=h,
        json=dict(name="Mira", description="Author", opening="Start"),
    )
    client.post(root + "chats", headers=h, json=dict(character_id=1, model_id=1))

    def status():
        return client.get(route, headers=h).json()

    seen = []

    def chunks():
        yield b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
        seen.append(status()["preview"])
        assert client.get(route, headers=other).status_code == 404
        if mode == "cancelled":
            client.delete(route + "/" + status()["id"], headers=h)
        if mode != "failed":
            yield b'data: {"choices":[{"delta":{"content":" there"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":5}}\n\ndata: [DONE]\n\n'

    def respond(req):
        assert json.loads(req.content)["stream"]
        return httpx.Response(200, content=chunks())

    factory = httpx.Client
    monkeypatch.setattr(
        gateway,
        "httpx",
        SimpleNamespace(
            Client=lambda **kw: factory(transport=httpx.MockTransport(respond), **kw)
        ),
    )
    pool = client.app.state.pool
    for mode in ("failed", "cancelled", "done"):
        assert (
            client.post(
                route, headers=h, json={"key": str(uuid4()), "text": "hello"}
            ).status_code
            == 200
        )
        assert worker.run_one(pool, config)
        job = status()
        assert job["status"] == mode and job["preview"] == ""
        user = client.get(root + "users/me", headers=h).json()
        assert user["balance"] == (1 if mode == "done" else 2) and not user["reserved"]
    assert seen == ["hello"] * 3
    with pool.connection() as db:
        meta = db.execute(
            "SELECT metadata FROM generation_jobs WHERE status='done'"
        ).fetchone()["metadata"]
        assert meta["cost"] == 0.00002 and meta["streamed"]
        assert db.execute(
            "SELECT content FROM messages WHERE role='assistant'"
        ).fetchall() == [{"content": "hello there"}]
