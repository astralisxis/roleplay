from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from conftest import admin, login


def test_last_activation_is_atomic(env):
    client, _, _ = env
    users = [login(env, 321), login(env, 322)]
    owner, _ = admin(env)
    now = datetime.now(timezone.utc)
    data = dict(
        code="Launch",
        reward=7,
        activation_limit=1,
        starts=(now - timedelta(hours=1)).isoformat(),
        expires=(now + timedelta(days=1)).isoformat(),
        reason="campaign launch",
        audience="nonbuyers",
    )
    base = "/api/v1/admin/promos"
    assert client.post(base, headers=users[0], json=data).status_code == 403
    r = client.post(base, headers=owner, json=data)
    assert r.status_code == 200, r.text
    assert client.post(base, headers=owner, json=data).status_code == 409

    def redeem(h, code="Launch"):
        return client.post("/api/v1/promos", headers=h, json={"code": code})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(redeem, users))
    codes = [r.status_code for r in responses]
    assert sorted(codes) == [200, 409]
    winner = users[codes.index(200)]
    assert redeem(winner).json() == {"applied": False}
    assert client.get("/api/v1/wallet", headers=winner).json()["balance"] == 9
    assert client.get(base, headers=owner).json()[0]["remaining"] == 0
    assert (
        client.post(
            base, headers=owner, json={**data, "code": "Buy", "audience": "buyers"}
        ).status_code
        == 200
    )
    assert redeem(winner, "Buy").status_code == 409
    assert (
        client.patch(
            base + "/Buy",
            headers=owner,
            json={"enabled": False, "reason": "campaign paused"},
        ).status_code
        == 200
    )
    assert not client.get(base, headers=owner).json()[0]["enabled"]
    assert (
        client.post(
            base,
            headers=owner,
            json={**data, "code": "Invalid", "expires": data["starts"]},
        ).status_code
        == 422
    )


def test_consent_revision_and_history(env):
    client, config, _ = env
    h = login(env)
    owner, _ = admin(env)
    url = "/api/v1/admin/settings"

    def save(**fields):
        return client.patch(
            url, headers=owner, json={"reason": "settings change", **fields}
        )

    assert save(age_text="Новые условия").status_code == 422
    assert save(brand="   ").status_code == 422
    assert save(privacy_url="https://").status_code == 422
    assert (
        save(
            age_text="Новые условия",
            age_version="v2",
            memory_enabled=False,
            system_prompt="A",
        ).status_code
        == 200
    )
    assert not config.memory_enabled
    assert client.get("/api/v1/wallet", headers=h).status_code == 403
    assert save(age_version="local-1").status_code==200
    assert client.get("/api/v1/wallet",headers=h).status_code==403
    assert save(system_prompt="B").status_code == 200
    assert client.get(url + "/prompts", headers=h).status_code == 403
    versions = client.get(url + "/prompts", headers=owner).json()
    assert versions[0]["previous"] == "A" and versions[0]["value"] == "B"
    assert save(system_prompt=versions[0]["previous"]).status_code == 200
    assert config.system_prompt == "A"
