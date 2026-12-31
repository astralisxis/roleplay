from uuid import uuid4

from conftest import admin, login

from app import payments


def test_daily_infrastructure_costs(env):
    client, config, _ = env
    config.net_usd_per_star = 0.01
    user = login(env)
    owner, _ = admin(env)
    report = "/api/v1/admin/analytics"
    url = report + "/infrastructure"

    def read(days=2):
        return client.get(report + f"?days={days}&detail=true", headers=owner).json()

    yesterday, today = read()["series"]
    item = dict(day=today["day"], revision=0, amount="4.12", reason="Hosting")
    assert client.put(url, headers=user, json=item).status_code == 403
    for patch in ({"amount": -1}, {"day": "2999-01-01"}, {"reason": "   "}):
        assert client.put(url, headers=owner, json=item | patch).status_code == 422
    for _ in range(2):
        assert client.put(url, headers=owner, json=item).json()["revision"] == 1
    item["amount"] = "3.14"
    assert client.put(url, headers=owner, json=item).status_code == 409
    assert (
        client.put(url, headers=owner, json=item | {"revision": 1}).json()["revision"]
        == 2
    )
    assert (
        client.put(
            url, headers=owner, json=item | {"day": yesterday["day"]}
        ).status_code
        == 200
    )
    result = read()
    assert float(result["metrics"]["margin_usd"]) == -6.28
    assert float(result["series"][-1]["margin_usd"]) == -3.14
    assert result["metrics"]["infrastructure_days"] == 2
    assert float(read(1)["metrics"]["infrastructure_cost"]) == 3.14
    with client.app.state.pool.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM admin_audit_logs WHERE action='infrastructure.updated'"
            ).fetchone()["n"]
            == 3
        )


def test_stars_comparison_is_read_only(env, monkeypatch):
    client, _, _ = env
    user = login(env)
    owner, _ = admin(env)
    endpoint = "/api/v1/admin/payments/stars?offset=100"
    assert client.get(endpoint, headers=user).status_code == 403
    with client.app.state.pool.connection() as db:
        oid = db.execute(
            """INSERT INTO payment_orders(user_id,tokens,amount,status,charge_id,paid_at,terms_version,request_key)
            VALUES(1,100,10,'paid','test-charge',now(),'test',%s) RETURNING id""",
            (uuid4(),),
        ).fetchone()["id"]
    user_data = dict(
        type="user",
        transaction_type="invoice_payment",
        user={"id": 123, "first_name": "private"},
        invoice_payload=str(oid),
    )
    original = dict(id="test-charge", amount=10, source=user_data)

    def telegram(config, method, **args):
        assert method == "getStarTransactions" and args == dict(offset=100, limit=100)
        return dict(
            transactions=[
                original,
                dict(id="test-charge", receiver=user_data, amount=10),
                original | dict(amount=1),
                original | dict(id="other"),
                dict(receiver={"type": "fragment"}),
            ]
        )

    monkeypatch.setattr(payments, "bot", telegram)
    r = client.get(endpoint, headers=owner)
    assert r.is_success and "private" not in r.text and "test-charge" not in r.text
    result = r.json()
    assert result["checked"] == 4 and result["received"] == 5
    assert [(x["position"], x["reason"]) for x in result["issues"]] == [
        (102, "unconfirmed"),
        (103, "mismatch"),
        (104, "unknown"),
    ]
    assert client.get("/api/v1/wallet", headers=user).json()["balance"] == 2
    assert client.get("/api/v1/payments", headers=user).json()[0]["status"] == "paid"


def test_stars(env, monkeypatch):
    client, c, _ = env
    c.terms_url = "https://example.org/terms"
    c.support_url = "https://example.org/contact"
    h = login(env)
    a, _ = admin(env)
    sent = []

    def telegram(config, method, **data):
        sent.append((method, data))
        return "https://example.org/test" if method == "createInvoiceLink" else True

    monkeypatch.setattr(payments, "bot", telegram)
    assert (
        client.put(
            "/api/v1/admin/payments/packages/100", headers=a, json={"stars": 10}
        ).status_code
        == 200
    )
    body = dict(tokens=100, key=str(uuid4()), terms_version="test1", accepted=False)
    assert client.post("/api/v1/payments", headers=h, json=body).status_code == 422
    body["accepted"] = True
    oid = client.post("/api/v1/payments", headers=h, json=body).json()["id"]

    def balance():
        return client.get("/api/v1/wallet", headers=h).json()["balance"]

    def send(event):
        return client.post(
            "/api/v1/telegram/webhook",
            headers={
                "X-Telegram-Bot-Api-Secret-Token": c.webhook_secret.get_secret_value()
            },
            json=event,
        )

    payment = dict(
        currency="XTR",
        invoice_payload=oid,
        total_amount=10,
        telegram_payment_charge_id=str(uuid4()),
    )
    data = {"message": {"chat": {"id": 123}, "successful_payment": payment}}
    assert client.post("/api/v1/telegram/webhook", json=data).status_code == 403
    send({"pre_checkout_query": {**payment, "from": {"id": 123}, "id": "test"}})
    assert sent[-1][1]["ok"] and balance() == 2
    assert (
        send(
            {
                "message": {
                    "chat": {"id": 123},
                    "successful_payment": {**payment, "total_amount": 9},
                }
            }
        ).status_code
        == 409
    )
    for _ in range(2):
        assert send(data).status_code == 200
    assert balance() == 102
    c.max_parallel_generations = 1
    c.ai_url = "https://example.invalid/v1"
    c.ai_key = c.bot_token
    assert client.put(
        "/api/v1/admin/models",
        headers=a,
        json=dict(name="test", remote_id="test", enabled=True),
    ).is_success
    assert client.post(
        "/api/v1/characters",
        headers=h,
        json=dict(name="R", description="D", opening="intro"),
    ).is_success
    assert client.post(
        "/api/v1/chats", headers=h, json=dict(character_id=1, model_id=1)
    ).is_success
    report = "/api/v1/admin/analytics?detail=true"
    assert client.get(report, headers=a).json()["metrics"]["margin_usd"] is None
    assert (
        client.patch(
            "/api/v1/admin/settings",
            headers=a,
            json={"reason": "Test payout rate", "net_usd_per_star": 0.0123},
        ).status_code
        == 200
    )
    result = client.get(report, headers=a).json()
    assert (
        float(result["metrics"]["margin_usd"])
        == float(result["series"][-1]["margin_usd"])
        == 0.123
    )

    def refund_in_flight(config, method, **data):
        assert method == "refundStarPayment"
        assert client.get("/api/v1/wallet", headers=h).json()["reserved"] == 100
        check = client.get("/api/v1/admin/payments/reconciliation", headers=a).json()
        assert (
            check["refund_ids"] == [oid] and check["accounts"] == check["orders"] == 0
        )
        url = "/api/v1/branches/1/generate"
        job = client.post(url, headers=h, json=dict(key=str(uuid4()), text="hello"))
        assert job.is_success, job.text
        assert client.delete(url + "/" + job.json()["id"], headers=h).json()[
            "cancelled"
        ]
        return True

    with monkeypatch.context() as mock:
        mock.setattr(payments, "bot", refund_in_flight)
        assert client.post(
            "/api/v1/admin/payments/" + oid + "/refund", headers=a
        ).is_success
    assert (
        send(
            {"message": {"chat": {"id": 123}, "refunded_payment": payment}}
        ).status_code
        == 200
    )
    assert balance() == 2
    assert float(client.get(report, headers=a).json()["metrics"]["margin_usd"]) == 0
    check = client.get("/api/v1/admin/payments/reconciliation", headers=a).json()
    assert check["orders"] == check["accounts"] == check["pending"] == 0
    assert (
        send({"message": {"chat": {"id": 123}, "text": "/paysupport"}}).status_code
        == 200
    )
    assert sent[-1][0] == "sendMessage"
