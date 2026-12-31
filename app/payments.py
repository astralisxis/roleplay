import hmac
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .auth import adult, audit, owner
from .wallet import post

router = APIRouter()


def bot(config, method, **payload):
    if not config.bot_token:
        raise HTTPException(503, "bot_unconfigured")
    try:
        response = httpx.post(
            "https://api.telegram.org/bot"
            + config.bot_token.get_secret_value()
            + "/"
            + method,
            json=payload,
            timeout=5,
        )
        data = response.json()
        if data.get("ok"):
            return data["result"]
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    raise HTTPException(502, "telegram_error")


class Order(BaseModel):
    key: UUID
    tokens: int
    accepted: bool = Field(strict=True)
    terms_version: str


@router.post("/payments")
def invoice(body: Order, request: Request, uid=Depends(adult)):
    c = request.app.state.config
    if (
        not c.webhook_secret
        or not c.terms_url
        or not c.support_url
        or not c.terms_version
    ):
        raise HTTPException(503, "not_configured")
    if not body.accepted or body.terms_version != c.terms_version:
        raise HTTPException(422, "terms_required")
    with request.app.state.pool.connection() as db, db.transaction():
        package = db.execute(
            "SELECT * FROM token_packages WHERE tokens=%s AND stars IS NOT NULL FOR SHARE",
            (body.tokens,),
        ).fetchone()
        if not package:
            raise HTTPException(404, "unavailable")
        row = db.execute(
            """INSERT INTO payment_orders(user_id,tokens,amount,request_key,terms_version) VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(user_id,request_key) DO UPDATE SET request_key=excluded.request_key RETURNING *""",
            (uid, body.tokens, package["stars"], body.key, c.terms_version),
        ).fetchone()
        if (
            row["tokens"] != body.tokens
            or row["status"] != "created"
            or row["terms_version"] != c.terms_version
        ):
            raise HTTPException(409, "key_conflict")
    link = bot(
        c,
        "createInvoiceLink",
        title=f"{body.tokens} токенов",
        description="Токены для диалогов",
        payload=str(row["id"]),
        currency="XTR",
        provider_token="",
        prices=[{"label": "Токены", "amount": row["amount"]}],
    )
    return {"url": link, "id": row["id"]}


@router.get("/payments")
def history(request: Request, uid=Depends(adult)):
    return orders(request, uid)


def orders(request, uid=None):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT id,user_id,tokens,amount,currency,status,created_at,paid_at,refunded_at FROM payment_orders WHERE %s::bigint IS NULL OR user_id=%s ORDER BY created_at DESC LIMIT 100""",
            (uid, uid),
        ).fetchall()


def match(db, payer, event):
    try:
        oid = UUID(str(event.get("invoice_payload")))
    except ValueError:
        return None
    return db.execute(
        """SELECT o.*,u.telegram_id,u.status AS account_status FROM payment_orders o JOIN users u ON u.id=o.user_id
       WHERE o.id=%s AND u.telegram_id=%s AND o.amount=%s AND o.currency=%s FOR UPDATE OF o""",
        (oid, payer, event.get("total_amount"), event.get("currency")),
    ).fetchone()


def refunded(db, row):
    if row["status"] == "refunded":
        return
    if row["status"] not in ("paid", "refunding"):
        raise HTTPException(409, "review_payment")
    if row["status"] == "refunding":
        db.execute(
            "UPDATE token_accounts SET reserved=reserved-%s WHERE user_id=%s",
            (row["tokens"], row["user_id"]),
        )
    post(
        db,
        row["user_id"],
        -row["tokens"],
        "refund",
        "Возврат Stars",
        str(row["id"]),
        "refund:" + str(row["id"]),
    )
    db.execute(
        "UPDATE payment_orders SET status='refunded',refunded_at=now() WHERE id=%s",
        (row["id"],),
    )


@router.post("/telegram/webhook")
def webhook(request: Request, update: dict):
    c = request.app.state.config
    if not c.webhook_secret or not hmac.compare_digest(
        request.headers.get("X-Telegram-Bot-Api-Secret-Token", "").encode(),
        c.webhook_secret.get_secret_value().encode(),
    ):
        raise HTTPException(403, "restricted")
    q = update.get("pre_checkout_query")
    msg = update.get("message", {})
    if q:
        with request.app.state.pool.connection() as db, db.transaction():
            row = match(db, q["from"]["id"], q)
            ok = bool(
                row
                and row["status"] == "created"
                and row["account_status"] == "active"
                and row["terms_version"] == c.terms_version
            )
        bot(
            c,
            "answerPreCheckoutQuery",
            pre_checkout_query_id=q["id"],
            ok=ok,
            **({} if ok else {"error_message": "Заказ недоступен"}),
        )
    elif msg.get("successful_payment") or msg.get("refunded_payment"):
        event = msg.get("successful_payment") or msg["refunded_payment"]
        charge = event.get("telegram_payment_charge_id")
        with request.app.state.pool.connection() as db, db.transaction():
            row = match(db, msg["chat"]["id"], event)
            if (
                not row
                or not charge
                or (row["charge_id"] and row["charge_id"] != charge)
            ):
                raise HTTPException(409, "review_payment")
            if "refunded_payment" in msg:
                refunded(db, row)
            elif row["status"] == "created":
                db.execute(
                    "UPDATE payment_orders SET status='paid',charge_id=%s,paid_at=now() WHERE id=%s",
                    (charge, row["id"]),
                )
                post(
                    db,
                    row["user_id"],
                    row["tokens"],
                    "purchase",
                    "Telegram Stars",
                    str(row["id"]),
                    "payment:" + str(row["id"]),
                )
    elif (
        msg.get("text", "").split(" ")[0].split("@")[0] == "/paysupport"
        and c.support_url
    ):
        bot(
            c,
            "sendMessage",
            chat_id=msg["chat"]["id"],
            text="Поддержка по платежам: " + c.support_url,
        )
    return {"ok": True}


@router.get("/admin/payments")
def admin_orders(request: Request, actor=Depends(owner)):
    return orders(request)


@router.get("/admin/payments/stars")
def compare_stars(
    request: Request, offset: int = Query(0, ge=0, le=2147483547), actor=Depends(owner)
):
    # Never use absence from a page as evidence that a charge was reversed.
    result = bot(
        request.app.state.config, "getStarTransactions", offset=offset, limit=100
    )
    rows = result.get("transactions") if isinstance(result, dict) else None
    if (
        not isinstance(rows, list)
        or len(rows) > 100
        or not all(isinstance(r, dict) for r in rows)
    ):
        raise HTTPException(502, "telegram_error")
    invoices = []
    for i, row in enumerate(rows):
        refund = "receiver" in row
        partner = row.get("receiver" if refund else "source")
        if (
            not isinstance(partner, dict)
            or partner.get("type") != "user"
            or partner.get("transaction_type") != "invoice_payment"
        ):
            continue
        charge = row.get("id")
        if (
            not isinstance(charge, str)
            or not charge
            or not isinstance(partner.get("user"), dict)
            or type(row.get("amount")) is not int
        ):
            raise HTTPException(502, "telegram_error")
        invoices.append((i, row, partner, refund))
    with request.app.state.pool.connection() as db:
        orders = {
            r["charge_id"]: r
            for r in db.execute(
                """SELECT o.id,o.charge_id,o.status,o.amount,u.telegram_id FROM payment_orders o
              JOIN users u ON u.id=o.user_id WHERE o.charge_id=ANY(%s::text[])""",
                ([r["id"] for _, r, _, _ in invoices],),
            )
        }
        issues = []
        for i, row, partner, refund in invoices:
            order = orders.get(row["id"])
            if not order:
                reason = "unknown"
            elif (
                order["amount"] != row["amount"]
                or row.get("nanostar_amount", 0) != 0
                or order["telegram_id"] != partner["user"].get("id")
                or partner.get("invoice_payload", str(order["id"])) != str(order["id"])
            ):
                reason = "mismatch"
            elif refund and order["status"] != "refunded":
                reason = "unconfirmed"
            elif not refund and order["status"] not in (
                "paid",
                "refunding",
                "refunded",
            ):
                reason = "uncredited"
            else:
                continue
            issues.append(
                dict(
                    position=offset + i + 1,
                    reason=reason,
                    order_id=order["id"] if order else None,
                )
            )
        audit(
            db, "stars.compare", offset, f"checked={len(invoices)} issues={len(issues)}"
        )
    return dict(
        offset=offset,
        received=len(rows),
        checked=len(invoices),
        issues=issues,
        more=len(rows) == 100,
    )


@router.get("/admin/payments/packages")
def admin_packages(request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT tokens,stars FROM token_packages ORDER BY tokens"
        ).fetchall()


class Price(BaseModel):
    stars: int | None = Field(None, ge=1, le=1000000)


@router.put("/admin/payments/packages/{tokens}")
def price(tokens: int, body: Price, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute(
            "UPDATE token_packages SET stars=%s WHERE tokens=%s", (body.stars, tokens)
        ).rowcount:
            raise HTTPException(404, "not_found")
        audit(db, "price.set", tokens, str(body.stars))
    return {"ok": True}


@router.post("/admin/payments/{oid}/refund")
def refund(oid: UUID, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        row = db.execute(
            "SELECT o.*,u.telegram_id FROM payment_orders o JOIN users u ON u.id=o.user_id WHERE o.id=%s FOR UPDATE OF o",
            (oid,),
        ).fetchone()
        if not row or row["status"] != "paid":
            raise HTTPException(409, "review_payment")
        if not db.execute(
            "UPDATE token_accounts SET reserved=reserved+%s WHERE user_id=%s AND balance-reserved>=%s",
            (row["tokens"], row["user_id"], row["tokens"]),
        ).rowcount:
            raise HTTPException(409, "spent_tokens")
        db.execute("UPDATE payment_orders SET status='refunding' WHERE id=%s", (oid,))
        audit(db, "refund.requested", oid)
    if (
        bot(
            request.app.state.config,
            "refundStarPayment",
            user_id=row["telegram_id"],
            telegram_payment_charge_id=row["charge_id"],
        )
        is not True
    ):
        raise HTTPException(502, "review_payment")
    with request.app.state.pool.connection() as db, db.transaction():
        current = db.execute(
            "SELECT * FROM payment_orders WHERE id=%s FOR UPDATE", (oid,)
        ).fetchone()
        refunded(db, current)
        audit(db, "refund.confirmed", oid)
    return {"status": "refunded"}
