from uuid import uuid4

import httpx
from conftest import admin, login

from app import gateway, moderation, server


def test_reconciliation_detects_mismatches(env):
    client, _, _ = env
    user = login(env)
    owner, _ = admin(env)
    endpoint = "/api/v1/admin/payments/reconciliation"
    assert client.get(endpoint, headers=user).status_code == 403

    def inspect():
        r = client.get(endpoint, headers=owner)
        assert r.is_success, r.text
        return r.json()

    initial = inspect()
    assert initial["accounts"] == initial["orders"] == initial["pending"] == 0
    with client.app.state.pool.connection() as db:
        db.execute("UPDATE token_accounts SET balance=balance+1")
        oid = db.execute(
            """INSERT INTO payment_orders(user_id,tokens,amount,status,charge_id,paid_at,terms_version,request_key)
        VALUES(1,100,10,'refunding','test-charge',now(),'test',%s) RETURNING id""",
            (uuid4(),),
        ).fetchone()["id"]
    result = inspect()
    assert result["account_ids"] == [1]
    assert result["refund_ids"] == result["order_ids"] == [str(oid)]
    assert inspect()["orders"] == 1


def test_queue_recovery(env, monkeypatch):
    client, config, _ = env
    h = login(env)
    a, _ = admin(env)
    url = "/api/v1/admin/queues"
    assert client.get(url, headers=h).status_code == 403
    config.moderation_remote_id = "moderator"
    pool = client.app.state.pool
    assert client.put(
        "/api/v1/admin/models",
        headers=a,
        json=dict(name="a", remote_id="a", enabled=True),
    ).is_success
    assert client.post(
        "/api/v1/characters",
        headers=h,
        json=dict(name="N", description="description", opening="hello"),
    ).is_success
    assert client.post(
        "/api/v1/chats", headers=h, json=dict(character_id=1, model_id=1)
    ).is_success
    assert client.post(
        "/api/v1/branches/1/generate",
        headers=h,
        json=dict(key=str(uuid4()), text="hello"),
    ).is_success
    with pool.connection() as db:
        db.execute("""INSERT INTO media_assets(user_id,kind,status,created_at) VALUES
        (1,'image','processing',now()-interval '11 minutes'),(1,'image','processing',now())""")

    def state():
        return client.get(url, headers=a).json()

    before = state()
    assert before["media"]["expired"] == 1 and before["media"]["running"] == 2
    assert before["generation"]["pending"] == before["moderation"]["pending"] == 1
    server.cleanup(pool, config)

    def deny(*args):
        httpx.Response(
            401, request=httpx.Request("POST", "https://example.invalid")
        ).raise_for_status()

    monkeypatch.setattr(gateway, "complete", deny)
    assert moderation.run_one(pool, config)
    after = state()
    assert after["media"] == dict(pending=0, running=1, expired=0, failed=1)
    assert after["moderation"]["failed"] == 1 and not after["moderation"]["pending"]
