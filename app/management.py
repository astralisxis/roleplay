from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from .auth import adult, audit, owner
from .chats import model
from .config import Settings
from .memory import branch, require_idle
from .preferences import GenerationPolicy, GenerationPreferences

router = APIRouter()

Segment = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]


class Membership(BaseModel):
    segments: list[Segment] = Field(max_length=32)
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")


@router.patch("/admin/users/{uid}/segments")
def assign_segments(uid: int, body: Membership, request: Request, actor=Depends(owner)):
    if "all" in body.segments:
        raise HTTPException(422, "invalid_input")
    segments = sorted(set(body.segments))
    with request.app.state.pool.connection() as db, db.transaction():
        if not db.execute(
            "UPDATE users SET model_segments=%s WHERE id=%s AND status!='deleting'",
            (segments, uid),
        ).rowcount:
            raise HTTPException(404, "not_found")
        audit(db, "account.segments", uid, body.reason + " | " + ",".join(segments))
        return {"segments": segments}


class ModelInput(BaseModel):
    segment: Segment = "all"
    name: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=500)
    remote_id: str = Field(min_length=1, max_length=180)
    enabled: bool = False
    position: int = 0
    context_bytes: int = Field(24000, ge=2000, le=500000)
    output: int = Field(800, ge=16, le=16384)
    streaming: bool = False
    speed: str = Field("", max_length=60)
    provider: str = Field("", max_length=80)
    input_per_million: float | None = Field(None, ge=0, le=1000000)
    output_per_million: float | None = Field(None, ge=0, le=1000000)


@router.get("/admin/models")
def models(request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        return db.execute(
            "SELECT id,name,description,remote_id,enabled,position,limits,capabilities,cost,segment FROM ai_models ORDER BY position,id"
        ).fetchall()


@router.put("/admin/models")
def configure(body: ModelInput, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db, db.transaction():
        row = db.execute(
            """INSERT INTO ai_models(name,description,remote_id,adapter,enabled,position,limits,capabilities,cost,segment)
            VALUES(%s,%s,%s,'chat_completions',%s,%s,%s,%s,%s,%s)
            ON CONFLICT(adapter,remote_id) DO UPDATE SET name=excluded.name,
            segment=CASE WHEN %s THEN excluded.segment ELSE ai_models.segment END,
            description=excluded.description,enabled=excluded.enabled,position=excluded.position,
            limits=excluded.limits,capabilities=ai_models.capabilities||excluded.capabilities,cost=excluded.cost RETURNING id""",
            (
                body.name,
                body.description,
                body.remote_id,
                body.enabled,
                body.position,
                Jsonb({"context_bytes": body.context_bytes, "output": body.output}),
                Jsonb(body.model_dump(include={"streaming", "speed", "provider"})),
                Jsonb(
                    body.model_dump(
                        include={"input_per_million", "output_per_million"},
                        exclude_none=True,
                    )
                ),
                body.segment,
                "segment" in body.model_fields_set,
            ),
        ).fetchone()
        audit(
            db,
            "model.updated",
            row["id"],
            body.segment if "segment" in body.model_fields_set else None,
        )
        return row


class Options(GenerationPreferences):
    model_id: int | None = None
    confirm: bool = Field(False, strict=True)
    title: str | None = Field(None, min_length=1, max_length=120)
    pinned: bool | None = None
    archived: bool | None = None
    mode: Literal["roleplay", "author"] | None = None
    direction: str | None = Field(None, max_length=700)
    constraints: str | None = Field(None, max_length=700)


@router.patch("/branches/{bid}/settings")
def options(bid: int, body: Options, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db, db.transaction():
        b = branch(db, uid, bid, True)
        require_idle(db, bid)
        if body.model_id is not None and b["model_id"] != body.model_id:
            if not body.confirm:
                raise HTTPException(409, "confirm_switch")
            model(db, body.model_id, uid)
        settings = body.model_dump(
            exclude_none=True,
            exclude={"confirm", "model_id", "title", "archived", "pinned"},
        )
        request.app.state.config.generation_policy.validate_input(settings)
        return db.execute(
            """UPDATE story_branches SET model_id=coalesce(%s,model_id), title=coalesce(%s,title),
            pinned=coalesce(%s,pinned),archived=coalesce(%s,archived),settings=settings||%s,updated_at=now()
            WHERE id=%s RETURNING *""",
            (
                body.model_id,
                body.title,
                body.pinned,
                body.archived,
                Jsonb(settings),
                bid,
            ),
        ).fetchone()


class Search(BaseModel):
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")
    query: str = Field("", max_length=160)
    telegram_id: int | None = None
    user_id: int | None = None
    branch_id: int | None = None
    character_id: int | None = None
    since: datetime | None = None
    until: datetime | None = None
    before: int = 2**63 - 1


@router.post("/admin/conversations")
def search(body: Search, request: Request, actor=Depends(owner)):
    where = ["m.active", "m.id<%s"]
    args = [body.before]
    for field, value in [
        ("u.telegram_id", body.telegram_id),
        ("u.id", body.user_id),
        ("b.id", body.branch_id),
        ("b.character_id", body.character_id),
    ]:
        if value is not None:
            where.append(field + "=%s")
            args.append(value)
    if body.query.strip():
        where.append("to_tsvector('simple',m.content) @@ plainto_tsquery('simple',%s)")
        args.append(body.query)
    if body.since:
        where.append("m.created_at>=%s")
        args.append(body.since)
    if body.until:
        where.append("m.created_at<%s")
        args.append(body.until)
    if len(where) < 3:
        raise HTTPException(422, "filter_required")
    with request.app.state.pool.connection() as db, db.transaction():
        rows = db.execute(
            """SELECT m.id,m.branch_id,c.user_id,m.role,m.content,m.created_at FROM messages m
            JOIN story_branches b ON b.id=m.branch_id JOIN chats c ON c.id=b.chat_id
            JOIN users u ON u.id=c.user_id WHERE """
            + " AND ".join(where)
            + " ORDER BY m.id DESC LIMIT 50",
            args,
        ).fetchall()
        audit(
            db,
            "conversation.search",
            "branches:" + ",".join(map(str, sorted({r["branch_id"] for r in rows}))),
            body.reason,
        )
        for bid in {r["branch_id"] for r in rows}:
            audit(db, "conversation.view", bid, body.reason)
        return rows


class PlatformSettings(BaseModel):
    generation_policy: GenerationPolicy | None = None
    reason: str = Field(min_length=3, max_length=240, pattern=r"\S")
    brand: str | None = Field(None, min_length=1, max_length=80)
    age_text: str | None = Field(None, min_length=1, max_length=500)
    age_version: str | None = Field(None, min_length=1, max_length=100)
    terms_version: str | None = Field(None, min_length=1, max_length=100)
    terms_url: str | None = Field(None, max_length=2000)
    privacy_url: str | None = Field(None, max_length=2000)
    support_url: str | None = Field(None, max_length=2000)
    start_tokens: int | None = Field(None, ge=0, le=1000000)
    daily_tokens: int | None = Field(None, ge=0, le=1000000)
    max_message: int | None = Field(None, ge=1, le=30000)
    max_parallel_generations: int | None = Field(None, ge=1, le=32)
    show_relationships: bool | None = None
    memory_enabled: bool | None = None
    moderation_remote_id: str | None = Field(None, max_length=180)
    moderation_categories: str | None = Field(None, min_length=1, max_length=2500)
    session_gap_minutes: int | None = Field(None, ge=1, le=1440)
    net_usd_per_star: float | None = Field(None, ge=0, le=1000)
    memory_remote_id: str | None = Field(None, max_length=180)
    system_prompt: str | None = Field(None, max_length=12000)

    @model_validator(mode="after")
    def validate_urls(self):
        if any(
            getattr(self, key) and not getattr(self, key).startswith("https://")
            for key in ("terms_url", "privacy_url", "support_url")
        ):
            raise ValueError("Legal and support links require HTTPS")
        return self


PLATFORM_KEYS = (
    "generation_policy",
    "brand",
    "age_text",
    "age_version",
    "terms_version",
    "terms_url",
    "privacy_url",
    "support_url",
    "start_tokens",
    "daily_tokens",
    "max_message",
    "max_parallel_generations",
    "show_relationships",
    "memory_enabled",
    "memory_remote_id",
    "system_prompt",
    "moderation_remote_id",
    "moderation_categories",
    "session_gap_minutes",
    "net_usd_per_star",
)


def apply_settings(pool, config):
    with pool.connection() as db:
        values = db.execute("SELECT key,value FROM platform_settings").fetchall()
    changes = {r["key"]: r["value"] for r in values if r["key"] in PLATFORM_KEYS}
    candidate = Settings(_env_file=None, **(config.model_dump() | changes))
    for key in changes:
        setattr(config, key, getattr(candidate, key))


@router.get("/admin/settings/prompts")
def prompt_history(request: Request, actor=Depends(owner), before: int = 2**63 - 1):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT id,previous,value,reason,created_at FROM setting_revisions
            WHERE key='system_prompt' AND id<%s ORDER BY id DESC LIMIT 20""",
            (before,),
        ).fetchall()


@router.get("/admin/settings")
def platform_settings(request: Request, actor=Depends(owner)):
    config = request.app.state.config
    with request.app.state.pool.connection() as db:
        saved = {
            row["key"]: row["value"]
            for row in db.execute(
                "SELECT key,value FROM platform_settings WHERE key=ANY(%s)",
                (list(PLATFORM_KEYS),),
            ).fetchall()
        }
    return {key: saved.get(key, getattr(config, key, "")) for key in PLATFORM_KEYS}


@router.patch("/admin/settings")
def update_platform_settings(
    body: PlatformSettings, request: Request, actor=Depends(owner)
):
    changes = body.model_dump(exclude_none=True, exclude={"reason"})
    if not changes:
        raise HTTPException(422, "invalid_input")
    config = request.app.state.config
    if (
        "memory_remote_id" in changes
        and changes["memory_remote_id"]
        and not (config.ai_url and config.ai_key)
    ):
        raise HTTPException(409, "memory_unconfigured")
    if (
        changes.get("age_text", config.age_text) != config.age_text
        and changes.get("age_version", config.age_version) == config.age_version
    ):
        raise HTTPException(422, "age_version_required")
    try:
        candidate = Settings(_env_file=None, **(config.model_dump() | changes))
    except ValueError:
        raise HTTPException(422, "invalid_input") from None
    with request.app.state.pool.connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(40786912)")
        for key, value in changes.items():
            previous = db.execute(
                "SELECT value FROM platform_settings WHERE key=%s", (key,)
            ).fetchone()
            db.execute(
                """INSERT INTO platform_settings(key,value) VALUES(%s,%s)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()""",
                (key, Jsonb(value)),
            )
            db.execute(
                """INSERT INTO setting_revisions(key,previous,value,reason)
                VALUES(%s,%s,%s,%s)""",
                (
                    key,
                    Jsonb(
                        previous["value"]
                        if previous
                        else config.model_dump(mode="json", include={key})[key]
                    ),
                    Jsonb(value),
                    body.reason,
                ),
            )
            audit(db, "setting.updated", key, body.reason)
    for key in changes:
        setattr(config, key, getattr(candidate, key))
    return changes
