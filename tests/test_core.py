from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from conftest import admin, login, signed

from app.database import migrate


def test_identity_age_and_session(env):
    client, c, _ = env
    assert client.get("/api/v1/users/me").status_code == 401
    data = signed(c, 777)
    for raw in (
        data + "a",
        data + "&user=123",
        signed(c, 777, 500),
        signed(c, 777, -600),
        "hash=abc",
    ):
        assert (
            client.post("/api/v1/auth/telegram", json={"initData": raw}).status_code
            == 401
        )
    h = login(env, accept=False)
    for path in ("users/me", "wallet", "admin/users", "admin/audit"):
        assert client.get("/api/v1/" + path, headers=h).status_code == 403
    for value in (False, 1, "true"):
        assert (
            client.post(
                "/api/v1/users/me/consent",
                headers=h,
                json={"accepted": value, "version": c.age_version},
            ).status_code
            == 422
        )
    h = login(env)
    assert client.get("/api/v1/users/me", headers=h).json()["telegram_id"] == 123
    assert client.get("/api/v1/admin/users", headers=h).status_code == 403
    c.age_version = "next"
    assert client.get("/api/v1/users/me", headers=h).status_code == 403
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 200
    assert client.get("/api/v1/users/me", headers=h).status_code == 401


def test_account_export_and_deletion(env):
    client, _, _ = env
    pool = client.app.state.pool
    user = login(env)
    with pool.connection() as db:
        db.execute(
            "INSERT INTO analytics_events(user_id,event) VALUES(1,'privacy_test')"
        )
    export = client.get("/api/v1/users/me/export", headers=user)
    assert export.status_code == 200
    assert export.json()["profile"]["telegram_id"] == 123
    assert export.json()["wallet"]["balance"] == 2
    assert export.json()["analytics_events"][0]["event"] == "privacy_test"
    deleted = client.delete("/api/v1/users/me", headers=user)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/api/v1/users/me", headers=user).status_code == 401
    with pool.connection() as db:
        account = db.execute("SELECT balance,reserved FROM token_accounts WHERE user_id=1").fetchone()
        person = db.execute("SELECT status,name,avatar FROM users WHERE id=1").fetchone()
        entries = db.execute("SELECT amount,kind FROM token_transactions WHERE user_id=1 ORDER BY id").fetchall()
        analytics = db.execute(
            "SELECT user_id FROM analytics_events WHERE event='privacy_test'"
        ).fetchone()
    assert account["balance"] == 0 and account["reserved"] == 0
    assert person["status"] == "deleting" and person["name"] == "Удалённый пользователь"
    assert entries[-1]["kind"] == "account_close" and entries[-1]["amount"] == -2
    assert analytics["user_id"] is None


def test_mfa_and_block(env):
    client, c, _ = env
    user = login(env)
    h, body = admin(env)
    assert client.post("/api/v1/admin/auth", json=body).status_code == 401
    assert client.get("/api/v1/wallet", headers=h).status_code == 403
    assert (
        client.get("/api/v1/admin/users?telegram_id=123", headers=h).json()[0][
            "balance"
        ]
        == 2
    )
    assert (
        client.patch(
            "/api/v1/admin/users/1",
            headers=h,
            json={"status": "blocked", "reason": "test"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/wallet", headers=user).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/telegram", json={"initData": signed(c, 123)}
        ).status_code
        == 403
    )
    assert "account.blocked" in [
        e["action"] for e in client.get("/api/v1/admin/audit", headers=h).json()
    ]


def test_ledger_concurrency_and_constraints(env):
    client, _, _ = env
    user = login(env)
    h, _ = admin(env)
    body = {"user_id": 1, "amount": 4, "key": str(uuid4()), "reason": "test"}
    with ThreadPoolExecutor(4) as workers:
        results = list(
            workers.map(
                lambda _: client.post("/api/v1/admin/tokens", headers=h, json=body),
                range(6),
            )
        )
        assert sum(r.json()["applied"] for r in results) == 1
        results = list(
            workers.map(
                lambda _: client.post("/api/v1/wallet/daily", headers=user), range(4)
            )
        )
        assert sum(r.json()["applied"] for r in results) == 1
    assert (
        client.post(
            "/api/v1/admin/tokens", headers=h, json={**body, "amount": 3}
        ).status_code
        == 409
    )
    assert client.get("/api/v1/wallet", headers=user).json()["balance"] == 7
    with client.app.state.pool.connection() as db:
        migrate(db)
        assert db.execute(
            "SELECT balance=ledger AND held=reserved AS ok FROM reconciliation"
        ).fetchone()["ok"]
        with pytest.raises(psycopg.errors.RaiseException):
            db.execute("DELETE FROM token_transactions")
        with pytest.raises(psycopg.errors.RaiseException):
            db.execute("UPDATE admin_audit_logs SET reason=NULL")


def test_limits_and_no_sensitive_echo(env):
    client, c, password = env
    for i in range(6):
        r = client.post(
            "/api/v1/admin/auth", json={"password": "bad", "code": "000000"}
        )
        assert r.status_code == (401 if i < 5 else 429)
    assert (
        password
        not in client.post("/api/v1/admin/auth", json={"password": password}).text
    )
    assert c.bot_token.get_secret_value() not in client.get("/api/v1/config").text
