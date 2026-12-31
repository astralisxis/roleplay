import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from redis import Redis

from . import (
    analytics,
    auth,
    characters,
    chats,
    management,
    media,
    memory,
    moderation,
    operations,
    payments,
    recall,
    social,
    tunnel,
    users,
    wallet,
    worker,
)
from .config import ROOT
from .database import migrate, new_pool

log = logging.getLogger("uvicorn.error")


def cleanup(pool, config):
    with pool.connection() as conn:
        conn.execute("DELETE FROM sessions WHERE expires<=now()")
        conn.execute("DELETE FROM limits WHERE expires<=now()")
        # Do not repeat a paid media request after losing the original process.
        conn.execute(
            "UPDATE media_assets SET status='failed' WHERE status='processing' AND created_at<now()-interval '10 minutes'"
        )
    for _ in range(100):
        if not media.purge_one(pool, config):
            break


def create_app(config):
    pool = new_pool(config)
    cache = (
        Redis.from_url(
            config.redis_url.get_secret_value(),
            socket_timeout=3,
            socket_connect_timeout=3,
        )
        if config.redis_url
        else None
    )

    @asynccontextmanager
    async def lifespan(app):
        pool.open()
        stop = asyncio.Event()

        async def maintain():
            while not stop.is_set():
                try:
                    await asyncio.to_thread(cleanup, pool, config)
                except Exception as exc:
                    log.error(
                        json.dumps(
                            {"event": "cleanup_failed", "type": type(exc).__name__}
                        )
                    )
                try:
                    await asyncio.wait_for(stop.wait(), 30)
                except TimeoutError:
                    pass

        async def process(run):
            while not stop.is_set():
                try:
                    if await asyncio.to_thread(run, pool, config):
                        continue
                except Exception as exc:
                    log.error(
                        json.dumps(
                            {"event": "worker_failed", "type": type(exc).__name__}
                        )
                    )
                try:
                    await asyncio.wait_for(stop.wait(), 0.75)
                except TimeoutError:
                    pass

        tasks = []
        app.state.connector = None
        try:
            with pool.connection() as db:
                migrate(db)
            management.apply_settings(pool, config)
            if cache:
                cache.ping()
            if config.tunnel_enabled:
                binary = await asyncio.to_thread(tunnel.preflight, config)
                app.state.connector = tunnel.Connector(config, binary)
                tasks.append(asyncio.create_task(app.state.connector.supervise(stop)))
            tasks.append(asyncio.create_task(maintain()))
            if config.environment != "test":
                for _ in range(config.generation_workers):
                    tasks.append(asyncio.create_task(process(worker.run_one)))
                tasks.append(asyncio.create_task(process(recall.run_one)))
                tasks.append(asyncio.create_task(process(moderation.run_one)))
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            pool.close()
            if cache:
                cache.close()

    local = config.environment != "production"
    app = FastAPI(
        title="Roleplay API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if local else None,
        openapi_url="/openapi.json" if local else None,
        redoc_url=None,
    )
    app.state.pool = pool
    app.state.config = config

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "invalid_input"}, 422)

    def ip_limit(host):
        with pool.connection() as db:
            auth.throttle(db, "ip:" + host, config.api_per_minute * 3)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        start = time.monotonic()
        try:
            request.state.visitor = tunnel.visitor(request, config)
            if (
                request.url.path.startswith("/api/")
                and request.url.path != "/api/v1/telegram/webhook"
            ):
                await asyncio.to_thread(ip_limit, request.state.visitor)
            result = await call_next(request)
        except HTTPException as exc:
            result = JSONResponse({"detail": exc.detail}, exc.status_code)
        except Exception as exc:
            log.error(
                json.dumps({"event": "request_failed", "type": type(exc).__name__})
            )
            result = JSONResponse({"detail": "internal_error"}, 500)
        route = request.scope.get("route")
        log.info(
            json.dumps(
                {
                    "route": getattr(route, "path", "static"),
                    "status": result.status_code,
                    "ms": round((time.monotonic() - start) * 1000),
                }
            )
        )
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["Cache-Control"] = "no-store"
        if request.url.path.startswith("/admin"):
            result.headers["Content-Security-Policy"] = (
                "frame-ancestors 'none'; default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'"
            )
        return result

    @app.get("/health")
    def health():
        return {"alive": True}

    def dependencies():
        try:
            with pool.connection() as db:
                db.execute("SELECT 1")
            if cache:
                cache.ping()
        except Exception:
            raise HTTPException(503, "not_ready") from None

    @app.get("/ready")
    async def ready():
        await asyncio.to_thread(dependencies)
        if app.state.connector:
            async with httpx.AsyncClient(timeout=1, trust_env=False) as client:
                if not await app.state.connector.ready(client):
                    raise HTTPException(503, "tunnel_not_ready")
        return {"ready": True}

    for module in (
        analytics,
        auth,
        users,
        wallet,
        characters,
        chats,
        memory,
        moderation,
        operations,
        payments,
        social,
        management,
        media,
    ):
        app.include_router(module.router, prefix="/api/v1")
    if (ROOT / "dist").is_dir():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True))
    return app
