from conftest import admin, login


def test_platform_settings_persist_and_apply(env):
    client, config, _ = env
    user = login(env)
    owner, _ = admin(env)
    base = "/api/v1/admin/settings"
    assert client.get(base, headers=user).status_code == 403
    response = client.patch(
        base,
        headers=owner,
        json={
            "brand": "New Brand",
            "daily_tokens": 3,
            "show_relationships": True,
            "system_prompt": "Keep narratives coherent.",
            "reason": "configure platform",
        },
    )
    assert response.status_code == 200, response.text
    assert (
        config.brand == "New Brand"
        and config.daily_tokens == 3
        and config.show_relationships
    )
    assert client.get("/api/v1/config").json()["brand"] == "New Brand"
    assert (
        client.get(base, headers=owner).json()["system_prompt"]
        == "Keep narratives coherent."
    )
    assert (
        client.patch(
            base,
            headers=owner,
            json={"privacy_url": "http://insecure.test", "reason": "should fail"},
        ).status_code
        == 422
    )
    with client.app.state.pool.connection() as db:
        assert (
            db.execute(
                "SELECT action FROM admin_audit_logs WHERE target='daily_tokens' ORDER BY id DESC LIMIT 1"
            ).fetchone()["action"]
            == "setting.updated"
        )
        rows = db.execute("SELECT key FROM platform_settings ORDER BY key").fetchall()
        assert {r["key"] for r in rows} >= {
            "brand",
            "daily_tokens",
            "show_relationships",
            "system_prompt",
        }


def test_user_admin_metrics(env):
    client, _, _ = env
    login(env)
    owner, _ = admin(env)
    row = client.get("/api/v1/admin/users?telegram_id=123", headers=owner).json()[0]
    assert {"messages", "answers", "tokens_purchased", "tokens_spent"} <= row.keys()
    assert row["messages"] == row["answers"] == 0
    base = f"/api/v1/admin/users/{row['id']}/history/"
    for kind in ("payments", "tokens", "chats", "violations", "reports", "actions"):
        response = client.get(base + kind, headers=owner)
        assert response.status_code == 200, response.text
        if kind == "tokens":
            (item,) = response.json()["items"]
            assert item["amount"] == 2 and "request_key" not in item
    assert client.get(base + "payments", headers=login(env, 222)).status_code == 403
