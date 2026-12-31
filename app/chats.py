from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .auth import adult
from .characters import PUBLIC
from .memory import branch, context, lock_story_user, require_idle
from .worker import release, rollback

router = APIRouter()


@router.get("/models")
def models(request: Request, uid=Depends(adult)):
    c = request.app.state.config
    if not c.ai_url or not c.ai_key:
        return []
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT id,name,description,capabilities,limits FROM available_models WHERE user_id=%s ORDER BY position,id",
            (uid,),
        ).fetchall()


def model(db, mid, uid):
    row = db.execute(
        "SELECT * FROM available_models WHERE id=%s AND user_id=%s FOR SHARE",
        (mid, uid),
    ).fetchone()
    if not row:
        raise HTTPException(409, "model_unavailable")
    return row


class Start(BaseModel):
    character_id: int
    model_id: int
    title: str = Field("", max_length=120)


@router.post("/chats")
@router.post("/chats/{chat_id}/branches")
def start(
    body: Start, request: Request, chat_id: int | None = None, uid=Depends(adult)
):
    with request.app.state.pool.connection() as db, db.transaction():
        lock_story_user(db, uid)
        model(db, body.model_id, uid)
        hero = db.execute(
            """SELECT c.*,v.profile FROM characters c JOIN character_versions v ON (v.character_id,v.version)=(c.id,c.version)
           WHERE c.id=%s AND c.status!='deleted' AND (c.author_id=%s OR ("""
            + PUBLIC
            + ")) FOR SHARE OF c",
            (body.character_id, uid),
        ).fetchone()
        if not hero:
            raise HTTPException(404, "not_found")
        title = body.title.strip() or hero["name"]
        if chat_id is None:
            chat_id = db.execute(
                "INSERT INTO chats(user_id,character_id,title) VALUES(%s,%s,%s) RETURNING id",
                (uid, hero["id"], title),
            ).fetchone()["id"]
        elif not db.execute(
            "SELECT 1 FROM chats WHERE id=%s AND user_id=%s AND character_id=%s",
            (chat_id, uid, hero["id"]),
        ).fetchone():
            raise HTTPException(404, "not_found")
        preferences = db.execute(
            "SELECT settings FROM users WHERE id=%s", (uid,)
        ).fetchone()["settings"]
        defaults = request.app.state.config.generation_policy.effective(
            preferences.get("generation", {})
        )
        b = db.execute(
            """INSERT INTO story_branches(chat_id,character_id,version,model_id,title,settings)
            VALUES(%s,%s,%s,%s,%s,%s) RETURNING *""",
            (
                chat_id,
                hero["id"],
                hero["version"],
                body.model_id,
                title,
                Jsonb(defaults),
            ),
        ).fetchone()
        db.execute(
            "INSERT INTO messages(branch_id,role,content) VALUES(%s,'intro',%s)",
            (b["id"], hero["profile"]["opening"]),
        )
        db.execute("INSERT INTO relationship_states(branch_id) VALUES(%s)", (b["id"],))
        db.execute(
            "INSERT INTO analytics_events(user_id,event) VALUES(%s,'branch_started')",
            (uid,),
        )
        return b


@router.get("/chats")
def chats(
    request: Request,
    uid=Depends(adult),
    offset: int = Query(0, ge=0),
    archived: bool | None = None,
    recent: bool = False,
    limit: int = Query(50, ge=1, le=50),
):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT b.*,m.name AS model,m.id AS model_id,h.name AS character FROM story_branches b JOIN chats c ON b.chat_id=c.id JOIN ai_models m ON m.id=b.model_id JOIN characters h ON h.id=b.character_id
          WHERE c.user_id=%s AND (%s::boolean IS NULL OR b.archived=%s)
          ORDER BY b.archived,CASE WHEN NOT %s THEN b.pinned END DESC,b.updated_at DESC,b.id DESC
          LIMIT %s OFFSET %s""",
            (uid, archived, archived, recent, limit, offset),
        ).fetchall()


@router.get("/branches/{bid}/messages")
def messages(bid: int, request: Request, uid=Depends(adult), before: int = 2**63 - 1):
    with request.app.state.pool.connection() as db:
        branch(db, uid, bid)
        return db.execute(
            "SELECT id,role,content,created_at,generation_id IS NOT NULL AS generated FROM messages WHERE branch_id=%s AND active AND id<%s ORDER BY id DESC LIMIT 40",
            (bid, before),
        ).fetchall()[::-1]


@router.delete("/branches/{bid}/messages/{mid}")
def truncate(bid: int, mid: int, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        branch(db, uid, bid, True)
        require_idle(db, bid)
        if not db.execute(
            "SELECT 1 FROM messages WHERE id=%s AND branch_id=%s AND active AND role!='intro'",
            (mid, bid),
        ).fetchone():
            raise HTTPException(404, "not_found")
        rollback(db, bid, mid)
        db.execute("DELETE FROM messages WHERE branch_id=%s AND id>=%s", (bid, mid))
        db.execute("UPDATE story_branches SET updated_at=now() WHERE id=%s", (bid,))
        return {"ok": True}


@router.delete("/branches/{bid}/messages")
def reset(bid: int, request: Request, clear_memory: bool, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        branch(db, uid, bid, True)
        require_idle(db, bid)
        if not clear_memory:
            db.execute(
                "DELETE FROM memories m WHERE branch_id=%s AND NOT EXISTS (SELECT 1 FROM current_memories c WHERE c.branch_id=m.branch_id AND c.id=m.id)",
                (bid,),
            )
            db.execute("UPDATE memories SET source_id=NULL WHERE branch_id=%s", (bid,))
        else:
            db.execute("DELETE FROM memories WHERE branch_id=%s", (bid,))
        db.execute("DELETE FROM messages WHERE branch_id=%s AND role!='intro'", (bid,))
        db.execute(
            "UPDATE story_branches SET state='{}',updated_at=now() WHERE id=%s", (bid,)
        )
        db.execute(
            "UPDATE relationship_states SET levels='{}' WHERE branch_id=%s", (bid,)
        )
        return {"ok": True}


class Generate(BaseModel):
    key: UUID
    kind: Literal["send", "retry", "continue", "edit"] = "send"
    text: str = Field("", max_length=30000)
    message_id: int | None = None


@router.post("/branches/{bid}/generate")
def generate(bid: int, body: Generate, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        b = branch(db, uid, bid, True)
        account = db.execute(
            "SELECT balance,reserved FROM token_accounts WHERE user_id=%s FOR UPDATE",
            (uid,),
        ).fetchone()
        old = db.execute(
            "SELECT id,status,branch_id FROM generation_jobs WHERE user_id=%s AND request_key=%s",
            (uid, body.key),
        ).fetchone()
        if old:
            if old["branch_id"] != bid:
                raise HTTPException(409, "key_conflict")
            return old
        require_idle(db, bid)
        m = model(db, b["model_id"], uid)
        if account["balance"] <= account["reserved"]:
            raise HTTPException(402, "insufficient")
        # Refund holds affect spendable balance, but do not occupy generation slots.
        cap = request.app.state.config.max_parallel_generations
        if (
            account["reserved"] >= cap
            and db.execute(
                "SELECT count(*) AS n FROM token_reservations WHERE user_id=%s AND status='reserved'",
                (uid,),
            ).fetchone()["n"]
            >= cap
        ):
            raise HTTPException(429, "generation_limit")
        if not db.execute(
            "UPDATE token_accounts SET reserved=reserved+1 WHERE user_id=%s AND balance>reserved",
            (uid,),
        ).rowcount:
            raise HTTPException(402, "insufficient")
        last = db.execute(
            "SELECT id,role FROM messages WHERE branch_id=%s AND active ORDER BY id DESC LIMIT 1",
            (bid,),
        ).fetchone()
        if body.kind in ("send", "edit"):
            if (
                not body.text.strip()
                or len(body.text) > request.app.state.config.max_message
            ):
                raise HTTPException(422, "invalid_input")
            if body.kind == "edit":
                if not db.execute(
                    "SELECT 1 FROM messages WHERE branch_id=%s AND id=%s AND active AND role='user'",
                    (bid, body.message_id),
                ).fetchone():
                    raise HTTPException(404, "not_found")
                rollback(db, bid, body.message_id)
                b = branch(db, uid, bid)
            sent = db.execute(
                "INSERT INTO messages(branch_id,role,content) VALUES(%s,'user',%s) RETURNING id",
                (bid, body.text),
            ).fetchone()
            if request.app.state.config.moderation_remote_id:
                db.execute(
                    "INSERT INTO moderation_jobs(message_id) VALUES(%s)", (sent["id"],)
                )
            db.execute(
                "INSERT INTO analytics_events(user_id,event) VALUES(%s,'message_sent')",
                (uid,),
            )
        elif (
            not last
            or last["role"] == "intro"
            or (body.kind == "continue" and last["role"] != "assistant")
        ):
            raise HTTPException(409, "no_message")
        replace = (
            last["id"] if body.kind == "retry" and last["role"] == "assistant" else None
        )
        config = request.app.state.config
        b["settings"] = config.generation_policy.effective(b["settings"])
        retrieval = {} if config.memory_enabled and config.embedding_model else None
        if replace:
            # Build the alternative without the previous answer's memory, but keep it on failure.
            with db.transaction(force_rollback=True):
                rollback(db, bid, replace)
                prompt = context(
                    db,
                    branch(db, uid, bid) | {"settings": b["settings"]},
                    m,
                    body.kind,
                    request.app.state.config.system_prompt,
                    retrieval,
                )
        else:
            prompt = context(
                db, b, m, body.kind, request.app.state.config.system_prompt, retrieval
            )
        payload = {
            "messages": prompt,
            "replace": replace,
            "response_length": b["settings"].get("response_length", "normal"),
        }
        if retrieval:
            payload["retrieval"] = retrieval
        job = db.execute(
            """INSERT INTO generation_jobs(user_id,branch_id,model_id,request_key,kind,status,payload)
            VALUES(%s,%s,%s,%s,%s,'pending',%s) RETURNING id,status,branch_id""",
            (uid, bid, m["id"], body.key, body.kind, Jsonb(payload)),
        ).fetchone()
        db.execute(
            "INSERT INTO token_reservations VALUES(%s,%s,'reserved',now()+interval '3 minutes')",
            (job["id"], uid),
        )
        return job


@router.get("/branches/{bid}/generate")
def status(bid: int, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        branch(db, uid, bid)
        return db.execute(
            """SELECT j.id,j.status,j.error,j.preview,m.id AS message_id,a.balance-a.reserved AS available
          FROM generation_jobs j JOIN token_accounts a ON a.user_id=j.user_id LEFT JOIN messages m ON m.generation_id=j.id
          WHERE j.branch_id=%s AND j.user_id=%s ORDER BY j.created_at DESC LIMIT 1""",
            (bid, uid),
        ).fetchone()


@router.delete("/branches/{bid}/generate/{jid}")
def cancel(bid: int, jid: UUID, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        branch(db, uid, bid, True)
        if not db.execute(
            "SELECT 1 FROM generation_jobs WHERE id=%s AND branch_id=%s", (jid, bid)
        ).fetchone():
            raise HTTPException(404, "not_found")
        return {"cancelled": release(db, jid, "cancelled")}
