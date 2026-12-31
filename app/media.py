import base64
import io
import uuid
from decimal import Decimal, InvalidOperation
from mimetypes import guess_extension

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from .auth import adult, audit, owner

router = APIRouter()
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/wav", "audio/mpeg", "audio/mp4"}


def endpoint(config, name):
    url = getattr(config, name + "_endpoint")
    model = getattr(config, name + "_model")
    if not url or not model or not config.media_api_key:
        raise HTTPException(503, name + "_unconfigured")
    return (
        url,
        model,
        {"Authorization": "Bearer " + config.media_api_key.get_secret_value()},
    )


def provider_cost(data):
    try:
        value = Decimal(str(data.get("usage", {}).get("cost")))
        return value if value.is_finite() and 0 <= value < 10**9 else None
    except (AttributeError, InvalidOperation, TypeError):
        return None


def check_active(db, uid):
    if not db.execute(
        "SELECT 1 FROM users WHERE id=%s AND status='active' FOR SHARE", (uid,)
    ).fetchone():
        raise HTTPException(403, "restricted")


def fail_asset(request, asset_id):
    with request.app.state.pool.connection() as db:
        db.execute(
            "UPDATE media_assets SET status='failed' WHERE id=%s AND status='processing'",
            (asset_id,),
        )


def begin_asset(request, uid, kind, provider, prompt=None):
    with request.app.state.pool.connection() as db, db.transaction():
        check_active(db, uid)
        return db.execute(
            "INSERT INTO media_assets(user_id,kind,provider,prompt,status) VALUES(%s,%s,%s,%s,'processing') RETURNING id",
            (uid, kind, provider, prompt),
        ).fetchone()["id"]


def finish_asset(request, asset_id, content, extension, cost=None, status="ready"):
    key = uuid.uuid4().hex + extension
    root = request.app.state.config.media_storage_dir
    root.mkdir(parents=True, exist_ok=True)
    target = root / key
    try:
        target.write_bytes(content)
        with request.app.state.pool.connection() as db:
            row = db.execute(
                """UPDATE media_assets SET storage_key=%s,cost=%s,status=%s
                WHERE id=%s AND status='processing' RETURNING id,kind,status,created_at""",
                (key, cost, status, asset_id),
            ).fetchone()
        if not row:
            target.unlink(missing_ok=True)
            raise HTTPException(404, "not_found")
        return row
    except Exception:
        target.unlink(missing_ok=True)
        raise


def image_bytes(data, max_bytes):
    if len(data) > max_bytes:
        raise HTTPException(413, "media_too_large")
    try:
        with Image.open(io.BytesIO(data)) as source:
            if (
                source.format not in {"PNG", "JPEG", "WEBP"}
                or source.width > 4096
                or source.height > 4096
            ):
                raise HTTPException(422, "invalid_image")
            source.load()
            cleaned = source.convert("RGB")
            output = io.BytesIO()
            cleaned.save(output, format="JPEG", quality=88, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "invalid_image") from None


class Prompt(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000, pattern=r"\S")


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    voice: str | None = Field(None, max_length=64)


@router.get("/media/config")
def media_config(request: Request, uid=Depends(adult)):
    config = request.app.state.config
    return {
        "image_generation": bool(config.image_endpoint and config.image_model),
        "speech_to_text": bool(config.stt_endpoint and config.stt_model),
        "text_to_speech": bool(config.tts_endpoint and config.tts_model),
        "max_upload_bytes": config.media_max_bytes,
        "voices": config.voice_options if config.tts_endpoint else [],
    }


@router.post("/media/images/upload")
def upload_image(request: Request, file: UploadFile = File(...), uid=Depends(adult)):
    if file.content_type not in IMAGE_TYPES:
        raise HTTPException(415, "invalid_image")
    data = file.file.read(request.app.state.config.media_max_bytes + 1)
    cleaned = image_bytes(data, request.app.state.config.media_max_bytes)
    asset_id = begin_asset(request, uid, "image", None)
    try:
        return finish_asset(request, asset_id, cleaned, ".jpg", status="review")
    except Exception:
        fail_asset(request, asset_id)
        raise


@router.post("/media/images/generate")
def generate_image(body: Prompt, request: Request, uid=Depends(adult)):
    url, model, headers = endpoint(request.app.state.config, "image")
    asset_id = begin_asset(request, uid, "image", model, body.prompt)
    try:
        with httpx.Client(timeout=90, follow_redirects=False) as client:
            response = client.post(
                url,
                headers=headers,
                json={
                    "model": model,
                    "prompt": body.prompt,
                    "response_format": "b64_json",
                },
            )
            response.raise_for_status()
            payload = response.json()
        encoded = payload["data"][0]["b64_json"]
        data = base64.b64decode(encoded, validate=True)
        cleaned = image_bytes(data, request.app.state.config.media_max_bytes)
        return finish_asset(
            request, asset_id, cleaned, ".jpg", provider_cost(payload), "review"
        )
    except Exception as exc:
        fail_asset(request, asset_id)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "media_provider_error") from None


@router.post("/media/transcribe")
def transcribe(request: Request, file: UploadFile = File(...), uid=Depends(adult)):
    mime = (file.content_type or "").split(";")[0].lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(415, "invalid_audio")
    data = file.file.read(request.app.state.config.media_max_bytes + 1)
    if not data or len(data) > request.app.state.config.media_max_bytes:
        raise HTTPException(413, "media_too_large")
    url, model, headers = endpoint(request.app.state.config, "stt")
    asset_id = begin_asset(request, uid, "audio_input", model)
    try:
        with httpx.Client(timeout=90, follow_redirects=False) as client:
            response = client.post(
                url,
                headers=headers,
                data={"model": model},
                files={
                    "file": ("voice" + (guess_extension(mime) or ".webm"), data, mime)
                },
            )
            response.raise_for_status()
            payload = response.json()
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty_transcript")
        with request.app.state.pool.connection() as db:
            if not db.execute(
                "UPDATE media_assets SET status='ready',cost=%s WHERE id=%s AND status='processing'",
                (provider_cost(payload), asset_id),
            ).rowcount:
                raise HTTPException(404, "not_found")
        return {"text": text.strip(), "asset_id": asset_id}
    except Exception as exc:
        fail_asset(request, asset_id)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "media_provider_error") from None


@router.post("/media/speech")
def synthesize(body: Speech, request: Request, uid=Depends(adult)):
    url, model, headers = endpoint(request.app.state.config, "tts")
    voices = request.app.state.config.voice_options
    if body.voice is not None and body.voice not in voices:
        raise HTTPException(422, "invalid_voice")
    asset_id = begin_asset(request, uid, "audio_output", model)
    try:
        with httpx.Client(timeout=90, follow_redirects=False) as client:
            response = client.post(
                url,
                headers=headers,
                json={
                    "model": model,
                    "input": body.text,
                    "voice": body.voice or voices[0],
                    "response_format": "mp3",
                },
            )
            response.raise_for_status()
            data = response.content
        if not data or len(data) > request.app.state.config.media_max_bytes:
            raise ValueError("invalid_audio_response")
        return finish_asset(
            request,
            asset_id,
            data,
            ".mp3",
            provider_cost({"usage": {"cost": response.headers.get("x-usage-cost")}}),
        )
    except Exception as exc:
        fail_asset(request, asset_id)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "media_provider_error") from None


@router.get("/media/assets/{asset_id}")
def asset(asset_id: uuid.UUID, request: Request, uid=Depends(adult)):
    with request.app.state.pool.connection() as db:
        row = db.execute(
            """SELECT storage_key,kind,status FROM media_assets a WHERE id=%s AND (
            a.user_id=%s OR (a.status='approved' AND EXISTS (
                SELECT 1 FROM characters c JOIN character_versions v
                ON v.character_id=c.id AND v.version=c.version
                WHERE c.status='published' AND c.visibility='public'
                AND v.profile->>'image_asset_id'=a.id::text)))""",
            (asset_id, uid),
        ).fetchone()
    return serve_file(request, row)


@router.get("/admin/media/{asset_id}/preview")
def preview(asset_id: uuid.UUID, request: Request, actor=Depends(owner)):
    with request.app.state.pool.connection() as db:
        row = db.execute(
            "SELECT storage_key,status FROM media_assets WHERE id=%s AND kind='image' AND status='review'",
            (asset_id,),
        ).fetchone()
        if row:
            audit(db, "media.preview", asset_id, "moderation")
    return serve_file(request, row)


def serve_file(request, row):
    if (
        not row
        or not row["storage_key"]
        or row["status"] not in {"ready", "review", "approved"}
    ):
        raise HTTPException(404, "not_found")
    root = request.app.state.config.media_storage_dir.resolve()
    target = (root / row["storage_key"]).resolve()
    if target.parent != root or not target.is_file():
        raise HTTPException(404, "not_found")
    content_type = "image/jpeg" if row["storage_key"].endswith(".jpg") else "audio/mpeg"
    return FileResponse(
        target, media_type=content_type, headers={"Cache-Control": "private, no-store"}
    )


class Review(BaseModel):
    status: str = Field(pattern="^(approved|rejected)$")
    reason: str = Field(min_length=3, max_length=300, pattern=r"\S")


@router.get("/admin/media")
def media_queue(
    request: Request, before: uuid.UUID | None = None, actor=Depends(owner)
):
    with request.app.state.pool.connection() as db:
        return db.execute(
            """SELECT id,user_id,kind,provider,prompt,status,created_at FROM media_assets
            WHERE status='review' AND (%s::uuid IS NULL OR id<%s::uuid)
            ORDER BY id DESC LIMIT 50""",
            (before, before),
        ).fetchall()


@router.patch("/admin/media/{asset_id}")
def moderate_media(
    asset_id: uuid.UUID, body: Review, request: Request, actor=Depends(owner)
):
    with request.app.state.pool.connection() as db, db.transaction():
        row = db.execute(
            "UPDATE media_assets SET status=%s WHERE id=%s AND status='review' RETURNING id",
            (body.status, asset_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "not_found")
        audit(db, "media." + body.status, asset_id, body.reason)
        return {"id": row["id"], "status": body.status}


def purge_one(pool, config):
    with pool.connection() as db, db.transaction():
        row = db.execute(
            "SELECT id,storage_key FROM media_assets WHERE status='deleting' ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"
        ).fetchone()
        if not row:
            return False
        if row["storage_key"]:
            root = config.media_storage_dir.resolve()
            target = (root / row["storage_key"]).resolve()
            if target.parent != root:
                raise ValueError("Invalid media storage key")
            target.unlink(missing_ok=True)
        db.execute("DELETE FROM media_assets WHERE id=%s", (row["id"],))
        return True
