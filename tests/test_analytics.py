from datetime import datetime, timedelta, timezone

from conftest import admin, login

from app import gateway


def test_service_costs_and_failed_requests(env, monkeypatch):
    client, config, _ = env
    h = login(env)
    a, _ = admin(env)
    config.ai_url = "https://example.invalid/v1"
    config.ai_key = config.bot_token
    config.net_usd_per_star = 0.01
    config.character_builder_model = "draft"
    assert client.put(
        "/api/v1/admin/models",
        headers=a,
        json=dict(
            name="draft",
            remote_id="draft",
            enabled=False,
            input_per_million=10,
            output_per_million=20,
        ),
    ).is_success

    def complete(config, model, messages):
        return (
            '{"name":"R","description":"D","opening":"Hello"}',
            gateway.usage_metadata(
                dict(prompt_tokens=1000, completion_tokens=500, cost=False), model
            ),
        )

    monkeypatch.setattr(gateway, "complete", complete)

    def build():
        return client.post(
            "/api/v1/characters/draft",
            headers=h,
            json={"idea": "A wandering clockmaker"},
        )

    def report():
        return client.get("/api/v1/admin/analytics?detail=true", headers=a).json()

    assert build().is_success
    data = report()
    assert data["services"][0]["estimated"] == 1
    for row in (data["metrics"], data["series"][-1]):
        assert float(row["service_cost"]) == 0.02 and float(row["margin_usd"]) == -0.02

    def fail(*args):
        raise TimeoutError

    monkeypatch.setattr(gateway, "complete", fail)
    assert build().status_code == 502
    data = report()
    assert data["services"][0]["failures"] == 1
    for row in (data["metrics"], data["series"][-1]):
        assert row["unpriced_services"] == 1 and row["margin_usd"] is None


def test_calendar_and_retention(env):
    client, _, _ = env
    h = login(env)
    a, _ = admin(env)
    base = "/api/v1/admin/analytics"
    day = datetime.now(timezone.utc).date() - timedelta(days=32)
    end = day + timedelta(days=30)
    with client.app.state.pool.connection() as db, db.transaction():
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        db.execute("UPDATE users SET created_at=%s WHERE telegram_id=123", (day,))
        for minutes in (-1, 0, 10, 40, 1440, 7 * 1440, 30 * 1440):
            db.execute(
                "INSERT INTO analytics_events(user_id,event,created_at) SELECT id,'message_sent',%s::date+make_interval(mins=>%s) FROM users WHERE telegram_id=123",
                (day, minutes),
            )
    assert client.get(base, headers=h).status_code == 403
    r = client.get(base, params=dict(since=day, until=end, detail=True), headers=a)
    assert r.status_code == 200, r.text
    result = r.json()
    m = result["metrics"]
    assert (
        m["registrations"] == 1 and m["sessions"] == 5 and m["session_seconds"] == 120
    )
    assert m["d1"] == m["d7"] == m["d30"] == 100
    assert m["cost_per_answer"] is None
    assert len(result["series"]) == 31 and result["series"][0]["registrations"] == 1
    assert (
        client.get(base, params=dict(since=end, until=day), headers=a).status_code
        == 422
    )
    assert (
        client.get(base, params=dict(since=day, until=day), headers=a).json()["d1"]
        is None
    )
