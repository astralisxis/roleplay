import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qsl

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr

router = APIRouter()
bearer = HTTPBearer(auto_error=False)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def verify_telegram(raw, token, max_age):
    try:
        pairs = parse_qsl(
            raw,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=32,
            errors="strict",
        )
        fields = dict(pairs)
        if len(pairs) != len(fields):
            raise ValueError
        signature = fields.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        if not hmac.compare_digest(
            hmac.new(key, check.encode(), "sha256").hexdigest(), signature
        ):
            raise ValueError
        if not 0 <= int(time.time()) - int(fields["auth_date"]) <= max_age:
            raise ValueError
        user = json.loads(fields["user"])
        if (
            type(user["id"]) is not int
            or not 0 < user["id"] < 2**63
            or user.get("is_bot")
        ):
            raise ValueError
        if not isinstance(user.get("first_name"), str):
            raise ValueError
        return user
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise HTTPException(401, "invalid_telegram") from None


def throttle(conn, key, limit, seconds=60):
    count = conn.execute(
        """INSERT INTO limits VALUES(%s,1,now()+%s * interval '1 second')
        ON CONFLICT(bucket) DO UPDATE SET hits=CASE WHEN limits.expires<=now() THEN 1 ELSE limits.hits+1 END,
        expires=CASE WHEN limits.expires<=now() THEN excluded.expires ELSE limits.expires END RETURNING hits""",
        (digest(key), seconds),
    ).fetchone()["hits"]
    if count > limit:
        raise HTTPException(429, "rate_limit")


def audit(conn, action, target, reason=None):
    conn.execute(
        "INSERT INTO admin_audit_logs(actor,action,target,reason) VALUES(%s,%s,%s,%s)",
        ("owner", action, str(target), reason),
    )


def issue(conn, scope, uid, ttl):
    token = secrets.token_urlsafe(40)
    conn.execute(
        "INSERT INTO sessions VALUES(%s,%s,%s,now()+%s*interval '1 second')",
        (digest(token), uid, scope, ttl),
    )
    return {"token": token, "expires_in": ttl}


def identity(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)
):
    if not credentials:
        raise HTTPException(401, "login_required")
    key = digest(credentials.credentials)
    with request.app.state.pool.connection() as conn:
        row = conn.execute(
            """SELECT s.scope,s.user_id,u.status, a.version IS NOT NULL AS adult
          FROM sessions s LEFT JOIN users u ON s.user_id=u.id
          LEFT JOIN user_age_consents a ON a.user_id=u.id AND a.version=%s AND a.metadata->>'text_sha256'=%s
          WHERE s.digest=%s AND s.expires>now()""",
            (request.app.state.config.age_version, digest(request.app.state.config.age_text),key),
        ).fetchone()
        if not row:
            raise HTTPException(401, "expired")
        throttle(
            conn,
            "principal:" + str(row["user_id"]),
            request.app.state.config.api_per_minute,
        )
        row["key"] = key
        return row


def registered(row=Depends(identity)):
    if row["scope"] != "user" or row["status"] != "active":
        raise HTTPException(403, "restricted")
    return row


def adult(row=Depends(registered)):
    if not row["adult"]:
        raise HTTPException(403, "age_required")
    return row["user_id"]


def owner(request: Request, row=Depends(identity)):
    if row["scope"] != "owner":
        raise HTTPException(403, "owner_only")
    with request.app.state.pool.connection() as conn:
        audit(conn, request.method, request.url.path)
    return "owner"


class Telegram(BaseModel):
    initData: str = Field(min_length=1, max_length=16384)


@router.get("/config")
def config(request: Request):
    c = request.app.state.config
    return dict(
        brand=c.brand,
        generation_policy=c.generation_policy.model_dump(),
        age_version=c.age_version,
        age_text=c.age_text,
        terms=c.terms_url,
        terms_version=c.terms_version,
        privacy=c.privacy_url,
        support=c.support_url,
        bot=c.bot_name,
        configured=bool(c.bot_token),
        owner_configured=bool(c.owner_totp and c.owner_password_hash),
        local=c.environment != "production",
        character_builder=bool(c.ai_url and c.ai_key and c.character_builder_model),
    )


@router.post("/auth/telegram")
def telegram(body: Telegram, request: Request):
    c = request.app.state.config
    if not c.bot_token:
        raise HTTPException(503, "bot_unconfigured")
    info = verify_telegram(
        body.initData, c.bot_token.get_secret_value(), c.auth_max_age
    )
    avatar = info.get("photo_url", "")
    if not isinstance(avatar, str) or not avatar.startswith("https://t.me/"):
        avatar = None
    with request.app.state.pool.connection() as db, db.transaction():
        uid = db.execute(
            """INSERT INTO users(telegram_id,name,avatar) VALUES(%s,%s,%s)
            ON CONFLICT(telegram_id) DO UPDATE SET seen_at=now(),name=excluded.name,avatar=excluded.avatar
            RETURNING id,status""",
            (info["id"], info["first_name"][:128], avatar),
        ).fetchone()
        if uid["status"] != "active":
            raise HTTPException(403, "restricted")
        user_id = uid["id"]
        created = db.execute(
            "INSERT INTO token_accounts(user_id) VALUES(%s) ON CONFLICT DO NOTHING RETURNING user_id",
            (user_id,),
        ).fetchone()
        if created and c.start_tokens:
            from .wallet import post

            post(
                db, user_id, c.start_tokens, "bonus", "Регистрация", "signup", "signup"
            )
        consent = db.execute(
            "SELECT 1 FROM user_age_consents WHERE user_id=%s AND version=%s AND metadata->>'text_sha256'=%s",
            (user_id, c.age_version,digest(c.age_text)),
        ).fetchone()
        return {**issue(db, "user", user_id, c.user_ttl), "adult": bool(consent)}


class Consent(BaseModel):
    accepted: bool = Field(strict=True)
    version: str


@router.post("/users/me/consent")
def consent(body: Consent, request: Request, row=Depends(registered)):
    if not body.accepted or body.version != request.app.state.config.age_version:
        raise HTTPException(422, "age_required")
    with request.app.state.pool.connection() as db:
        db.execute(
            "INSERT INTO user_age_consents(user_id,version,metadata) VALUES(%s,%s,jsonb_build_object('text_sha256',%s::text)) ON CONFLICT(user_id,version) DO UPDATE SET metadata=excluded.metadata,accepted_at=now()",
            (row["user_id"], body.version, digest(request.app.state.config.age_text)),
        )
    return {"adult": True}


class Login(BaseModel):
    password: SecretStr = Field(max_length=256)
    code: str = Field(pattern="^[0-9]{6}$")


@router.post("/admin/auth")
def admin_login(body: Login, request: Request):
    c = request.app.state.config
    if not c.owner_password_hash or not c.owner_totp:
        raise HTTPException(503, "owner_unconfigured")
    with request.app.state.pool.connection() as conn:
        throttle(conn, "login:" + request.state.visitor, 5, 300)
        throttle(conn, "owner-login", 30, 300)
        step = int(time.time()) // 30
        try:
            valid = PasswordHasher().verify(
                c.owner_password_hash.get_secret_value(),
                body.password.get_secret_value(),
            )
            valid = valid and pyotp.TOTP(c.owner_totp.get_secret_value()).verify(
                body.code, for_time=step * 30
            )
        except (VerificationError, InvalidHashError, ValueError):
            valid = False
        if not valid:
            audit(conn, "login.denied", "admin")
            raise HTTPException(401, "invalid_login")
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(189031)")
            if conn.execute(
                "INSERT INTO limits VALUES(%s,1,now()+interval '2 minutes') ON CONFLICT DO NOTHING",
                (digest("totp:" + str(step)),),
            ).rowcount:
                conn.execute("DELETE FROM sessions WHERE scope='owner'")
                audit(conn, "login", "admin")
                return issue(conn, "owner", None, c.owner_ttl)
            audit(conn, "login.reused", "admin")
        raise HTTPException(401, "invalid_login")


@router.post("/auth/logout")
def logout(request: Request, row=Depends(identity)):
    with request.app.state.pool.connection() as conn, conn.transaction():
        conn.execute("DELETE FROM sessions WHERE digest=%s", (row["key"],))
        if row["scope"] == "owner":
            audit(conn, "logout", "admin")
    return {"ok": True}
