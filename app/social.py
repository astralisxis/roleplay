from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .auth import adult, audit, owner
from .characters import ReportInput
from .memory import branch

router = APIRouter()


@router.get("/community/authors")
def authors(
    request: Request,
    following: bool = False,
    offset: int = Query(0, ge=0),
    uid=Depends(adult),
):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """WITH public AS (SELECT author_id,count(DISTINCT c.id) AS characters,count(h.id) AS launches
            FROM characters c LEFT JOIN chats h ON h.character_id=c.id WHERE c.status='published' AND c.visibility='public' GROUP BY author_id)
            SELECT u.id,u.name,count(f.user_id) AS followers,coalesce(p.characters,0) AS characters,coalesce(p.launches,0) AS launches
            FROM users u LEFT JOIN public p ON p.author_id=u.id LEFT JOIN author_follows f ON f.author_id=u.id
            WHERE u.status='active' AND ((NOT %s AND p.characters>0) OR (%s AND EXISTS(SELECT 1 FROM author_follows x WHERE x.user_id=%s AND x.author_id=u.id)))
            GROUP BY u.id,p.characters,p.launches ORDER BY followers DESC,launches DESC,u.id LIMIT 50 OFFSET %s""",
            (following, following, uid, offset),
        ).fetchall()


@router.get("/notifications")
def notifications(request: Request, uid=Depends(adult), before: int = 2**63 - 1):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT id,content,status,created_at FROM notifications WHERE user_id=%s AND id<%s ORDER BY id DESC LIMIT 50",
            (uid, before),
        ).fetchall()


@router.patch("/notifications/{nid}")
def mark_read(nid: int, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        if not db.execute(
            "UPDATE notifications SET status='read' WHERE id=%s AND user_id=%s",
            (nid, uid),
        ).rowcount:
            raise HTTPException(404, "not_found")
        return {"status": "read"}


@router.post("/comments/{mid}/report", status_code=202)
def report(mid: int, body: ReportInput, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute(
            """SELECT 1 FROM comments m JOIN characters c ON c.id=m.character_id
            WHERE m.id=%s AND m.status='published' AND c.status='published' AND c.visibility='public' FOR UPDATE OF m""",
            (mid,),
        ).fetchone():
            raise HTTPException(404, "not_found")
        if db.execute(
            "SELECT 1 FROM reports WHERE user_id=%s AND comment_id=%s AND status='review'",
            (uid, mid),
        ).fetchone():
            raise HTTPException(409, "report_pending")
        db.execute(
            "INSERT INTO reports(user_id,comment_id,reason) VALUES(%s,%s,%s)",
            (uid, mid, body.category + ": " + body.reason.strip()),
        )
        return {"status": "review"}


class Excerpt(BaseModel):
    id: int
    content: str = Field(min_length=1, max_length=12000)


class Publication(BaseModel):
    title: str = Field(min_length=1, max_length=100, pattern=r"\S")
    excerpts: list[Excerpt] = Field(min_length=1, max_length=20)
    confirmed: bool = Field(strict=True)


@router.post("/branches/{bid}/stories", status_code=202)
def publish(bid: int, body: Publication, request: Request, uid=Depends(adult)):
    selected = {item.id: item.content for item in body.excerpts}
    if (
        not body.confirmed
        or len(selected) != len(body.excerpts)
        or sum(map(len, selected.values())) > 24000
    ):
        raise HTTPException(422, "invalid_input")
    with request.app.state.pool.connection() as db, db.transaction():
        b = branch(db, uid, bid, True)
        if not db.execute(
            "SELECT 1 FROM characters WHERE id=%s AND version=%s AND visibility='public' AND status='published' FOR SHARE",
            (b["character_id"], b["version"]),
        ).fetchone():
            raise HTTPException(409, "story_private")
        rows = db.execute(
            "SELECT id,role,content FROM messages WHERE branch_id=%s AND active AND id=ANY(%s) ORDER BY id",
            (bid, list(selected)),
        ).fetchall()
        if len(rows) != len(selected) or any(
            r["content"] != selected[r["id"]] for r in rows
        ):
            raise HTTPException(409, "changed")
        return db.execute(
            "INSERT INTO published_stories(user_id,branch_id,title,excerpts) VALUES(%s,%s,%s,%s) RETURNING id,status",
            (uid, bid, body.title, Jsonb(rows)),
        ).fetchone()


@router.get("/stories")
def mine(request: Request, uid=Depends(adult), offset: int = Query(0, ge=0)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT id,title,status,created_at FROM published_stories WHERE user_id=%s ORDER BY created_at DESC,id LIMIT 50 OFFSET %s",
            (uid, offset),
        ).fetchall()


@router.get("/stories/{sid}")
def story(sid: UUID, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        row = db.execute(
            """SELECT s.title,s.excerpts,c.name AS character,c.id AS character_id FROM published_stories s
            JOIN story_branches b ON b.id=s.branch_id JOIN characters c ON c.id=b.character_id JOIN users u ON u.id=s.user_id
            WHERE s.id=%s AND s.status='published' AND c.status='published' AND c.visibility='public' AND c.version=b.version AND u.status='active'""",
            (sid,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "not_found")
        for item in row["excerpts"]:
            item.pop("id")
        return row


@router.delete("/stories/{sid}")
def withdraw(sid: UUID, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        if not db.execute(
            "DELETE FROM published_stories WHERE id=%s AND user_id=%s", (sid, uid)
        ).rowcount:
            raise HTTPException(404, "not_found")
        return {"deleted": True}


@router.get("/admin/stories")
def queue(request: Request, actor=Depends(owner), offset: int = Query(0, ge=0)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT id,title,excerpts,status FROM published_stories WHERE status IN ('review','published') ORDER BY (status='review') DESC,created_at,id LIMIT 50 OFFSET %s",
            (offset,),
        ).fetchall()


class Decision(BaseModel):
    status: Literal["published", "rejected", "hidden"]
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")


@router.patch("/admin/stories/{sid}")
def decide(sid: UUID, body: Decision, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        previous = "published" if body.status == "hidden" else "review"
        row = db.execute(
            "UPDATE published_stories SET status=%s WHERE id=%s AND status=%s RETURNING user_id,title",
            (body.status, sid, previous),
        ).fetchone()
        if not row:
            raise HTTPException(409, "changed")
        state = {
            "published": "опубликована",
            "rejected": "отклонена",
            "hidden": "скрыта",
        }[body.status]
        db.execute(
            "INSERT INTO notifications(user_id,content) VALUES(%s,%s)",
            (row["user_id"], "История «" + row["title"] + "» " + state),
        )
        audit(db, "story." + body.status, sid, body.reason)
        return {"status": body.status}
