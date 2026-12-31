from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from conftest import admin, login
from pydantic import SecretStr

from app import gateway, worker


def prepare(env):
    client, config, _ = env
    config.ai_url = "https://example.invalid/v1"
    config.ai_key = SecretStr("test-only")
    user = login(env)
    owner, _ = admin(env)
    for segment in ("all", "beta"):
        result = client.put(
            "/api/v1/admin/models",
            headers=owner,
            json=dict(name=segment, segment=segment, remote_id=segment, enabled=True),
        )
        assert result.status_code == 200, result.text
    assert client.post(
        "/api/v1/characters",
        headers=user,
        json=dict(name="R", description="D", opening="intro"),
    ).is_success
    return client, config, user, owner


def test_membership_revocation(env, monkeypatch):
    client, config, user, owner = prepare(env)
    path = "/api/v1/admin/users/1/segments"

    def assign(segments, headers=owner):
        return client.patch(
            path, headers=headers, json=dict(segments=segments, reason="access test")
        )

    def catalog():
        return [m["name"] for m in client.get("/api/v1/models", headers=user).json()]

    payload = dict(character_id=1, model_id=2)
    assert assign(["beta"], user).status_code == 403
    assert assign(["all"]).status_code == 422
    assert assign(["invalid name"]).status_code == 422
    assert catalog() == ["all"]
    assert client.post("/api/v1/chats", headers=user, json=payload).status_code == 409
    assert client.post(
        "/api/v1/chats", headers=user, json=dict(character_id=1, model_id=1)
    ).is_success
    base = "/api/v1/branches/1/"

    def switch():
        return client.patch(
            base + "settings", headers=user, json=dict(model_id=2, confirm=True)
        )

    assert switch().status_code == 409
    assert assign(["beta", "beta"]).json()["segments"] == ["beta"]
    assert catalog() == ["all", "beta"]
    assert switch().is_success
    assert client.put(
        "/api/v1/admin/models",
        headers=owner,
        json=dict(name="beta", remote_id="beta", enabled=True),
    ).is_success

    def send():
        return client.post(
            base + "generate", headers=user, json=dict(key=str(uuid4()), text="hello")
        )

    calls = []

    def complete(*_):
        calls.append(1)
        assert assign([]).is_success
        return "must not save", {}

    monkeypatch.setattr(gateway, "complete", complete)
    for revoke_before in (True, False):
        assert assign(["beta"]).is_success
        assert send().is_success
        if revoke_before:
            assert assign([]).is_success
        assert worker.run_one(client.app.state.pool, config)
        assert catalog() == ["all"]
        assert send().status_code == 409
        job = client.get(base + "generate", headers=user).json()
        assert job["available"] == 2 and job["error"] == "model_unavailable"
    assert calls == [1]
    assert not any(
        m["role"] == "assistant"
        for m in client.get(base + "messages", headers=user).json()
    )
    assert any(
        row["action"] == "account.segments"
        for row in client.get("/api/v1/admin/audit", headers=owner).json()
    )


def test_limit_serialized_across_branches(env):
    client, _, user, owner = prepare(env)
    for _ in range(2):
        assert client.post(
            "/api/v1/chats", headers=user, json=dict(character_id=1, model_id=1)
        ).is_success
    assert client.patch(
        "/api/v1/admin/settings",
        headers=owner,
        json=dict(max_parallel_generations=1, reason="limit test"),
    ).is_success
    attempts = [
        (f"/api/v1/branches/{n}/generate", dict(key=str(uuid4()), text="hello"))
        for n in (1, 2)
    ]

    def send(i):
        url, body = attempts[i]
        return client.post(url, headers=user, json=body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, range(2)))
    codes = [r.status_code for r in results]
    assert sorted(codes) == [200, 429]
    ok, busy = codes.index(200), codes.index(429)
    assert results[busy].json()["detail"] == "generation_limit"
    job = results[ok].json()["id"]
    assert send(ok).json()["id"] == job
    assert client.delete(attempts[ok][0] + "/" + job, headers=user).json()["cancelled"]
    assert send(busy).is_success
    assert client.get("/api/v1/wallet", headers=user).json()["reserved"] == 1
