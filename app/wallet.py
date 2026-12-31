from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field

from .auth import adult, audit, owner

router = APIRouter()


def post(db, uid, amount, kind, reason, reference, key):
    # Caller holds an explicit transaction; serialize on the account before checking retries.
    account = db.execute(
        "SELECT * FROM token_accounts WHERE user_id=%s FOR UPDATE", (uid,)
    ).fetchone()
    if not account:
        raise HTTPException(404, "not_found")
    old = db.execute(
        "SELECT * FROM token_transactions WHERE user_id=%s AND request_key=%s",
        (uid, key),
    ).fetchone()
    if old:
        if (old["amount"], old["kind"], old["reference"], old["reason"]) != (
            amount,
            kind,
            reference,
            reason,
        ):
            raise HTTPException(409, "key_conflict")
        return False
    if account["balance"] + amount < account["reserved"]:
        raise HTTPException(402, "insufficient")
    db.execute(
        "UPDATE token_accounts SET balance=balance+%s WHERE user_id=%s", (amount, uid)
    )
    db.execute(
        "INSERT INTO token_transactions(user_id,amount,kind,reason,reference,request_key) VALUES(%s,%s,%s,%s,%s,%s)",
        (uid, amount, kind, reason, reference, key),
    )
    return True


@router.get("/wallet")
def wallet(request: Request, uid=Depends(adult), before: int = 2**63 - 1):
    with request.app.state.pool.connection() as db:
        return {
            **db.execute(
                "SELECT balance,reserved FROM token_accounts WHERE user_id=%s", (uid,)
            ).fetchone(),
            "daily_tokens": request.app.state.config.daily_tokens,
            "daily_claimed": bool(
                db.execute(
                    "SELECT 1 FROM daily_rewards WHERE user_id=%s AND day=(now() AT TIME ZONE 'UTC')::date",
                    (uid,),
                ).fetchone()
            ),
            "history": db.execute(
                "SELECT id,kind,amount,reason,created_at FROM token_transactions WHERE user_id=%s AND id<%s ORDER BY id DESC LIMIT 50",
                (uid, before),
            ).fetchall(),
            "packages": db.execute(
                "SELECT * FROM token_packages WHERE stars IS NOT NULL ORDER BY tokens"
            ).fetchall(),
        }


class Adjustment(BaseModel):
    user_id: int
    amount: int = Field(ge=-10000000, le=10000000)
    reason: str = Field(min_length=3, max_length=300, pattern=r"\S")
    key: UUID


@router.post("/admin/tokens")
def adjust(body: Adjustment, request: Request, actor=Depends(owner)):
    if not body.amount:
        raise HTTPException(422, "zero_amount")
    with request.app.state.pool.connection() as db, db.transaction():
        applied = post(
            db,
            body.user_id,
            body.amount,
            "adjustment",
            body.reason,
            str(body.key),
            "admin:" + str(body.key),
        )
        if applied:
            audit(db, "tokens.adjust", body.user_id, body.reason)
        return {"applied": applied}


@router.post("/wallet/daily")
def daily(request: Request, uid=Depends(adult)):
    amount = request.app.state.config.daily_tokens
    if not amount:
        raise HTTPException(409, "disabled")
    with request.app.state.pool.connection() as db, db.transaction():
        day = db.execute(
            "INSERT INTO daily_rewards VALUES(%s,(now() AT TIME ZONE 'UTC')::date,%s) ON CONFLICT DO NOTHING RETURNING day",
            (uid, amount),
        ).fetchone()
        if day:
            post(
                db,
                uid,
                amount,
                "bonus",
                "Ежедневный бонус",
                str(day["day"]),
                "daily:" + str(day["day"]),
            )
        return {"applied": bool(day)}


class Campaign(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    reward: int = Field(ge=1, le=1_000_000)
    activation_limit: int = Field(ge=1, le=10_000_000)
    starts: AwareDatetime
    expires: AwareDatetime
    audience: Literal["all", "buyers", "nonbuyers"] = "all"
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")


@router.post("/admin/promos")
def create_campaign(body: Campaign, request: Request, actor=Depends(owner)):
    if body.expires <= body.starts:
        raise HTTPException(422, "invalid_period")
    with request.app.state.pool.connection() as db, db.transaction():
        created = db.execute(
            """INSERT INTO promo_codes(code,reward,remaining,activation_limit,starts,expires,rules)
            SELECT %s,%s,%s,%s,%s,%s,%s WHERE %s>now() ON CONFLICT DO NOTHING RETURNING code""",
            (
                body.code,
                body.reward,
                body.activation_limit,
                body.activation_limit,
                body.starts,
                body.expires,
                Jsonb({"audience": body.audience}),
                body.expires,
            ),
        ).fetchone()
        if not created:
            raise HTTPException(409, "promo_conflict")
        audit(db, "promo.created", body.code, body.reason)
        return created


@router.get("/admin/promos")
def campaigns(request: Request, after: str = "", actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT code,reward,remaining,activation_limit,starts,expires,enabled,rules
            FROM promo_codes WHERE code>%s ORDER BY code LIMIT 50""",
            (after,),
        ).fetchall()


class Activation(BaseModel):
    enabled: bool
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")


@router.patch("/admin/promos/{code}")
def toggle_campaign(
    code: str, body: Activation, request: Request, actor=Depends(owner)
):
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute(
            "UPDATE promo_codes SET enabled=%s WHERE code=%s", (body.enabled, code)
        ).rowcount:
            raise HTTPException(404, "not_found")
        audit(
            db, "promo.enabled" if body.enabled else "promo.disabled", code, body.reason
        )
        return {"enabled": body.enabled}


class Promo(BaseModel):
    code: str = Field(min_length=1, max_length=64)


@router.post("/promos")
def promo(body: Promo, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        row = db.execute(
            "SELECT * FROM promo_codes WHERE code=%s AND starts<=now() AND expires>now() AND enabled FOR UPDATE",
            (body.code,),
        ).fetchone()
        if not row:
            raise HTTPException(409, "promo_unavailable")
        if db.execute(
            "SELECT 1 FROM token_transactions WHERE user_id=%s AND request_key=%s",
            (uid, "promo:" + body.code),
        ).fetchone():
            return {"applied": False}
        rules = row["rules"]
        if not row["remaining"] or rules not in (
            {},
            {"audience": "all"},
            {"audience": "buyers"},
            {"audience": "nonbuyers"},
        ):
            raise HTTPException(409, "promo_unavailable")
        if rules.get("audience", "all") != "all":
            paid = db.execute(
                "SELECT 1 FROM payment_orders WHERE user_id=%s AND status='paid' LIMIT 1",
                (uid,),
            ).fetchone()
            if bool(paid) != (rules["audience"] == "buyers"):
                raise HTTPException(409, "promo_unavailable")
        applied = post(
            db, uid, row["reward"], "promo", "Промокод", body.code, "promo:" + body.code
        )
        if applied:
            db.execute(
                "UPDATE promo_codes SET remaining=remaining-1 WHERE code=%s",
                (body.code,),
            )
        return {"applied": applied}
