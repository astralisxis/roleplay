import json
import secrets
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .auth import adult, audit, owner
from .preferences import GenerationPreferences
from .wallet import post

router = APIRouter()


@router.get("/users/me")
def profile(request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT id,telegram_id,name,avatar,language,settings,balance,reserved FROM users
                JOIN token_accounts ON user_id=id WHERE id=%s""",
            (uid,),
        ).fetchone()


class Preferences(BaseModel):
    generation: GenerationPreferences | None = None
    theme: Literal["light", "dark", "system"] | None = None
    speech_enabled: bool | None = None
    voice: str | None = Field(None, max_length=64)


@router.patch("/users/me")
def preferences(body: Preferences, request: Request, uid=Depends(adult)):
    if body.generation is not None:
        request.app.state.config.generation_policy.validate_input(
            body.generation.model_dump(exclude_none=True)
        )
    if (
        body.voice is not None
        and body.voice not in request.app.state.config.voice_options
    ):
        raise HTTPException(422, "invalid_voice")
    with request.app.state.pool.connection() as db:
        return db.execute(
            "UPDATE users SET settings=settings||%s WHERE id=%s AND status='active' RETURNING settings",
            (Jsonb(body.model_dump(exclude_none=True)), uid),
        ).fetchone()


@router.get("/users/me/export")
def export_data(request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        user = db.execute(
            "SELECT id,telegram_id,name,avatar,language,settings,created_at FROM users WHERE id=%s AND status='active'",
            (uid,),
        ).fetchone()
        if not user:
            raise HTTPException(404, "not_found")
        characters = db.execute(
            """SELECT c.id,c.name,c.description,c.visibility,c.status,c.version,v.profile,v.created_at
            FROM characters c JOIN character_versions v ON (v.character_id=c.id AND v.version=c.version)
            WHERE c.author_id=%s ORDER BY c.id LIMIT 1000""",
            (uid,),
        ).fetchall()
        chats = db.execute(
            """SELECT c.id,c.character_id,c.title,c.created_at,b.id AS branch_id,b.title AS branch_title,
            b.settings,b.state,b.archived,b.pinned,b.updated_at
            FROM chats c LEFT JOIN story_branches b ON b.chat_id=c.id WHERE c.user_id=%s
            ORDER BY c.id,b.id LIMIT 5000""",
            (uid,),
        ).fetchall()
        messages = db.execute(
            """SELECT b.chat_id,m.branch_id,m.id,m.role,m.content,m.active,m.created_at
            FROM chats c JOIN story_branches b ON b.chat_id=c.id JOIN messages m ON m.branch_id=b.id
            WHERE c.user_id=%s ORDER BY m.id LIMIT 50000""",
            (uid,),
        ).fetchall()
        memories = db.execute(
            """SELECT b.chat_id,m.branch_id,m.kind,m.content,m.importance,m.confidence,m.pinned,m.created_at
            FROM chats c JOIN story_branches b ON b.chat_id=c.id JOIN memories m ON m.branch_id=b.id
            WHERE c.user_id=%s ORDER BY m.id LIMIT 20000""",
            (uid,),
        ).fetchall()
        wallet = db.execute(
            "SELECT balance,reserved FROM token_accounts WHERE user_id=%s", (uid,)
        ).fetchone()
        transactions = db.execute(
            "SELECT kind,amount,reason,reference,status,created_at FROM token_transactions WHERE user_id=%s ORDER BY id LIMIT 20000",
            (uid,),
        ).fetchall()
        payments = db.execute(
            "SELECT id,tokens,amount,currency,status,created_at,paid_at,refunded_at FROM payment_orders WHERE user_id=%s ORDER BY created_at LIMIT 10000",
            (uid,),
        ).fetchall()
        reactions = db.execute(
            "SELECT character_id,liked,favorite,rating,viewed_at FROM character_reactions WHERE user_id=%s ORDER BY character_id LIMIT 20000",
            (uid,),
        ).fetchall()
        follows = db.execute(
            "SELECT author_id FROM author_follows WHERE user_id=%s ORDER BY author_id LIMIT 20000",
            (uid,),
        ).fetchall()
        comments = db.execute(
            "SELECT id,character_id,content,status,created_at FROM comments WHERE user_id=%s ORDER BY id LIMIT 20000",
            (uid,),
        ).fetchall()
        reports = db.execute(
            "SELECT id,character_id,comment_id,reason,created_at FROM reports WHERE user_id=%s ORDER BY id LIMIT 20000",
            (uid,),
        ).fetchall()
        notifications = db.execute(
            "SELECT id,content,status,created_at FROM notifications WHERE user_id=%s ORDER BY id LIMIT 20000",
            (uid,),
        ).fetchall()
        daily_rewards = db.execute(
            "SELECT day,reward FROM daily_rewards WHERE user_id=%s ORDER BY day LIMIT 20000",
            (uid,),
        ).fetchall()
        media = db.execute(
            "SELECT id,kind,provider,prompt,cost,status,created_at FROM media_assets WHERE user_id=%s ORDER BY created_at LIMIT 20000",
            (uid,),
        ).fetchall()
        analytics = db.execute(
            "SELECT event,properties,created_at FROM analytics_events WHERE user_id=%s ORDER BY id LIMIT 20000",
            (uid,),
        ).fetchall()
        data = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "profile": user,
            "characters": characters,
            "chats_and_branches": chats,
            "messages": messages,
            "memories": memories,
            "wallet": wallet,
            "token_transactions": transactions,
            "payments": payments,
            "reactions": reactions,
            "author_follows": follows,
            "comments": comments,
            "reports": reports,
            "notifications": notifications,
            "stories": db.execute(
                "SELECT id,title,excerpts,status,created_at FROM published_stories WHERE user_id=%s ORDER BY created_at LIMIT 20000",
                (uid,),
            ).fetchall(),
            "daily_rewards": daily_rewards,
            "media_assets": media,
            "analytics_events": analytics,
            "limits": {
                "characters": 1000,
                "branches": 5000,
                "messages": 50000,
                "memories": 20000,
                "transactions": 20000,
                "payments": 10000,
                "other_records": 20000,
            },
        }
        encoded = json.dumps(data, ensure_ascii=False, default=str).encode()
        if len(encoded) > 20 * 1024 * 1024:
            raise HTTPException(413, "export_too_large")
        return data


@router.delete("/users/me")
def delete_account(request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        user = db.execute(
            "SELECT id FROM users WHERE id=%s AND status='active' FOR UPDATE", (uid,)
        ).fetchone()
        if not user:
            raise HTTPException(404, "not_found")
        jobs = db.execute(
            "SELECT id FROM generation_jobs WHERE user_id=%s AND status IN ('pending','running') FOR UPDATE",
            (uid,),
        ).fetchall()
        from .worker import release

        for job in jobs:
            release(db, job["id"], "account_deletion")
        account = db.execute(
            "SELECT balance,reserved FROM token_accounts WHERE user_id=%s FOR UPDATE",
            (uid,),
        ).fetchone()
        if account["reserved"]:
            raise HTTPException(409, "reserved_tokens_remain")
        if account["balance"]:
            post(
                db,
                uid,
                -account["balance"],
                "account_close",
                "Account deletion balance closure",
                str(uid),
                "account-close:" + str(uid),
            )
        db.execute("DELETE FROM chats WHERE user_id=%s", (uid,))
        db.execute("DELETE FROM character_reactions WHERE user_id=%s", (uid,))
        db.execute(
            "DELETE FROM author_follows WHERE user_id=%s OR author_id=%s", (uid, uid)
        )
        db.execute("DELETE FROM daily_rewards WHERE user_id=%s", (uid,))
        db.execute("DELETE FROM notifications WHERE user_id=%s", (uid,))
        db.execute("UPDATE media_assets SET status='deleting' WHERE user_id=%s", (uid,))
        db.execute("UPDATE analytics_events SET user_id=NULL WHERE user_id=%s", (uid,))
        db.execute(
            "UPDATE comments SET content='[удалено пользователем]',status='hidden' WHERE user_id=%s",
            (uid,),
        )
        db.execute(
            "UPDATE reports SET reason='[удалено пользователем]' WHERE user_id=%s",
            (uid,),
        )
        authored = db.execute(
            "SELECT id,version FROM characters WHERE author_id=%s FOR UPDATE", (uid,)
        ).fetchall()
        for character in authored:
            db.execute(
                "DELETE FROM character_tags WHERE character_id=%s", (character["id"],)
            )
            db.execute(
                "UPDATE character_versions SET profile='{}'::jsonb WHERE character_id=%s",
                (character["id"],),
            )
        db.execute(
            "UPDATE characters SET name='Удалённый персонаж',description='',visibility='private',status='deleted',featured=false WHERE author_id=%s",
            (uid,),
        )
        db.execute("DELETE FROM user_age_consents WHERE user_id=%s", (uid,))
        db.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        for _ in range(10):
            replacement = secrets.randbelow(2**62) + 1
            if not db.execute(
                "SELECT 1 FROM users WHERE telegram_id=%s", (replacement,)
            ).fetchone():
                break
        else:
            raise HTTPException(503, "account_deletion_unavailable")
        db.execute(
            "UPDATE users SET telegram_id=%s,name='Удалённый пользователь',avatar=NULL,language='ru',settings='{}',model_segments='{}',status='deleting' WHERE id=%s",
            (replacement, uid),
        )
        return {"deleted": True}


@router.get("/admin/users")
def users(
    request: Request,
    telegram_id: int | None = None,
    before: int = 2**63 - 1,
    actor=Depends(owner),
):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT u.id,u.telegram_id,u.name,u.status,u.model_segments,u.created_at,u.seen_at,a.balance,a.reserved,
            (SELECT count(*) FROM moderation_events e JOIN messages m ON m.id=e.message_id JOIN story_branches b ON b.id=m.branch_id JOIN chats c ON c.id=b.chat_id WHERE m.active AND c.user_id=u.id AND e.status='review') AS pending_signals,
            (SELECT count(*) FROM messages m JOIN story_branches b ON b.id=m.branch_id JOIN chats c ON c.id=b.chat_id WHERE c.user_id=u.id AND m.role='user') AS messages,
            (SELECT count(*) FROM generation_jobs j WHERE j.user_id=u.id AND j.status='done') AS answers,
            (SELECT coalesce(sum(p.tokens),0) FROM payment_orders p WHERE p.user_id=u.id AND p.status='paid') AS tokens_purchased,
            (SELECT coalesce(-sum(t.amount),0) FROM token_transactions t WHERE t.user_id=u.id AND t.kind='spend') AS tokens_spent
            FROM users u JOIN token_accounts a ON a.user_id=u.id
            WHERE u.id<%s AND (%s::bigint IS NULL OR u.telegram_id=%s) ORDER BY u.id DESC LIMIT 50""",
            (before, telegram_id, telegram_id),
        ).fetchall()


ACCOUNT_HISTORY = {
    "payments": """SELECT id,created_at,status,amount,tokens,paid_at,refunded_at FROM payment_orders
        WHERE user_id=%(uid)s ORDER BY created_at DESC,id DESC""",
    "tokens": """SELECT id,created_at,kind,amount,status,reason FROM token_transactions
        WHERE user_id=%(uid)s ORDER BY id DESC""",
    "chats": """SELECT c.id,c.created_at,c.character_id,count(b.id) AS branches FROM chats c
        LEFT JOIN story_branches b ON b.chat_id=c.id WHERE c.user_id=%(uid)s GROUP BY c.id ORDER BY c.id DESC""",
    "reports": """SELECT r.id,r.created_at,r.status,r.character_id,r.comment_id,r.user_id=%(uid)s AS submitted,r.decision
        FROM reports r LEFT JOIN characters c ON c.id=r.character_id LEFT JOIN comments k ON k.id=r.comment_id
        WHERE r.user_id=%(uid)s OR r.account_id=%(uid)s OR c.author_id=%(uid)s OR k.user_id=%(uid)s ORDER BY r.id DESC""",
    "violations": """SELECT e.id,e.created_at,e.risk,e.category,e.status,m.branch_id FROM moderation_events e
        JOIN messages m ON m.id=e.message_id JOIN story_branches b ON b.id=m.branch_id JOIN chats c ON c.id=b.chat_id
        WHERE c.user_id=%(uid)s AND m.active AND e.status<>'safe' ORDER BY e.id DESC""",
    "actions": """SELECT id,created_at,action,reason FROM admin_audit_logs WHERE target=%(uid)s::text
        AND action IN ('account.blocked','account.active','tokens.adjust') ORDER BY id DESC""",
}


@router.get("/admin/users/{uid}/history/{kind}")
def account_history(
    uid: int,
    kind: Literal["payments", "tokens", "chats", "reports", "violations", "actions"],
    request: Request,
    offset: int = Query(0, ge=0),
    actor=Depends(owner),
):
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute("SELECT id FROM users WHERE id=%s", (uid,)).fetchone():
            raise HTTPException(404, "not_found")
        rows = db.execute(
            ACCOUNT_HISTORY[kind] + " LIMIT 51 OFFSET %(offset)s",
            {"uid": uid, "offset": offset},
        ).fetchall()
        audit(db, "account.history." + kind, uid, "account review")
        return {"items": rows[:50], "has_more": len(rows) > 50}


class Block(BaseModel):
    status: Literal["active", "blocked"]
    reason: str = Field(min_length=3, max_length=300, pattern=r"\S")


@router.patch("/admin/users/{uid}")
def block(uid: int, body: Block, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute(
            "UPDATE users SET status=%s WHERE id=%s AND status!='deleting'",
            (body.status, uid),
        ).rowcount:
            raise HTTPException(404, "not_found")
        if body.status == "blocked":
            db.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        audit(db, "account." + body.status, uid, body.reason)
        return {"status": body.status}


@router.get("/admin/audit")
def logs(request: Request, before: int = 2**63 - 1, actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT * FROM admin_audit_logs WHERE id<%s ORDER BY id DESC LIMIT 100",
            (before,),
        ).fetchall()
