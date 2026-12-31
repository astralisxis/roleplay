from uuid import uuid4

from conftest import admin, login

from app import gateway, worker


def test_rollback_and_access_audit(env, monkeypatch):
    client, c, _ = env
    user = login(env)
    a, _ = admin(env)
    for name in ["first", "second"]:
        r = client.put(
            "/api/v1/admin/models",
            headers=a,
            json=dict(name=name, remote_id=name, enabled=True),
        )
        assert r.status_code == 200, r.text
    client.post(
        "/api/v1/characters",
        headers=user,
        json=dict(name="R", description="D", opening="Intro"),
    )
    client.post("/api/v1/chats", headers=user, json=dict(character_id=1, model_id=1))
    base = "/api/v1/branches/1/"
    assert (
        client.patch(base + "settings", headers=user, json={"model_id": 2}).status_code
        == 409
    )
    assert (
        client.patch(
            base + "settings", headers=user, json={"model_id": 2, "confirm": True}
        ).json()["model_id"]
        == 2
    )
    outputs = iter(["oldanswer", "newanswer"])
    monkeypatch.setattr(gateway, "complete", lambda *args: (next(outputs), {}))
    for data in [
        {"text": "oldtext"},
        {"text": "newtext", "kind": "edit", "message_id": 2},
    ]:
        result = client.post(
            base + "generate", headers=user, json={**data, "key": str(uuid4())}
        )
        assert result.status_code == 200, result.text
        worker.run_one(client.app.state.pool, c)
    assert [
        m["content"] for m in client.get(base + "messages", headers=user).json()
    ] == ["Intro", "newtext", "newanswer"]
    params = dict(query="newtext", reason="support")
    url = "/api/v1/admin/conversations"
    assert client.post(url, headers=user, json=params).status_code == 403
    assert client.post(url, headers=a, json=params).json()[0]["content"] == "newtext"
    assert any(
        x["action"] == "conversation.view" and x["reason"] == "support"
        for x in client.get("/api/v1/admin/audit", headers=a).json()
    )
    stats = client.get("/api/v1/admin/analytics", headers=a).json()
    assert stats["answers"] == stats["spent"] == 2
    assert {"dau", "wau", "mau", "avg_generation_seconds"} <= stats.keys()
    assert (
        client.get("/api/v1/admin/analytics?days=30", headers=a).json()["answers"] == 2
    )
