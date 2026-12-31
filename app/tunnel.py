"""Managed Cloudflare connector for a remotely configured named tunnel."""

import asyncio
import json
import logging
import os
import shutil
import socket
import subprocess
from ipaddress import ip_address
from pathlib import Path

import httpx
from fastapi import HTTPException

from .config import ROOT

log = logging.getLogger("uvicorn.error")


def child_env():
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "PATH",
        "LANG",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    }
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def preflight(cfg):
    binary = shutil.which(cfg.cloudflared_path)
    if not binary:
        raise RuntimeError(
            "Set CLOUDFLARED_PATH to the installed cloudflared executable"
        )
    binary = str(Path(binary).resolve())
    check = subprocess.run(
        [binary, "tunnel", "run", "--help"],
        env=child_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    if check.returncode or b"--token-file" not in check.stdout:
        raise RuntimeError("cloudflared with --token-file support required")
    if not cfg.tunnel_enabled:
        return binary
    for name in ("index.html", "admin/index.html"):
        if not (ROOT / "dist" / name).is_file():
            raise RuntimeError("Build frontend before starting the tunnel")
    token = cfg.tunnel_token_file.resolve()
    if (
        not token.is_file()
        or token.is_relative_to(ROOT)
        or not 0 < token.stat().st_size <= 16384
    ):
        raise RuntimeError("Invalid tunnel token file")
    if os.name != "nt" and token.stat().st_mode & 0o077:
        raise RuntimeError("Restrict tunnel token file to its owner")
    with token.open("rb") as f:
        if not f.read().strip():
            raise RuntimeError("Empty tunnel token file")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", cfg.tunnel_metrics_port))
    return binary


def visitor(request, cfg):
    peer = request.client.host
    if not cfg.tunnel_enabled:
        return peer
    if peer != "127.0.0.1":
        raise HTTPException(403, "origin_only")
    host = request.headers.get("host", "").lower()
    if host == f"127.0.0.1:{cfg.port}" and request.url.path in ("/health", "/ready"):
        return peer
    if host not in (cfg.tunnel_hostname, cfg.tunnel_hostname + ":443"):
        raise HTTPException(400, "invalid_host")
    try:
        if json.loads(request.headers["cf-visitor"])["scheme"] != "https":
            raise ValueError
        return str(ip_address(request.headers["cf-connecting-ip"]))
    except (KeyError, ValueError, TypeError):
        raise HTTPException(403, "https_required") from None


async def probe(client, url):
    try:
        return (await client.get(url)).status_code == 200
    except httpx.HTTPError:
        return False


class Connector:
    def __init__(self, cfg, binary):
        self.origin = f"http://127.0.0.1:{cfg.port}/health"
        metrics = f"127.0.0.1:{cfg.tunnel_metrics_port}"
        self.ready_url = f"http://{metrics}/ready"
        self.command = [
            binary,
            "tunnel",
            "--no-autoupdate",
            "--metrics",
            metrics,
            "run",
            "--token-file",
            str(cfg.tunnel_token_file),
        ]
        self.process = None

    async def ready(self, client):
        return (
            self.process is not None
            and self.process.returncode is None
            and await probe(client, self.ready_url)
        )

    async def supervise(self, stop):
        delay = 1
        async with httpx.AsyncClient(timeout=1, trust_env=False) as client:
            while not stop.is_set():
                if await probe(client, self.origin):
                    try:
                        self.process = await asyncio.create_subprocess_exec(
                            *self.command,
                            env=child_env(),
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        log.info('{"event":"tunnel_started"}')
                        connected = False
                        while not stop.is_set() and self.process.returncode is None:
                            healthy = await self.ready(client)
                            if connected != healthy:
                                connected = healthy
                                log.info(
                                    json.dumps(
                                        {"event": "tunnel_ready", "ready": healthy}
                                    )
                                )
                            if healthy:
                                delay = 1
                            await pause(stop, 2)
                    except OSError:
                        log.error('{"event":"tunnel_spawn_failed"}')
                    finally:
                        await self.shutdown()
                if not stop.is_set():
                    log.warning(json.dumps({"event": "tunnel_retry", "seconds": delay}))
                    await pause(stop, delay)
                    delay = min(delay * 2, 60)

    async def shutdown(self):
        proc, self.process = self.process, None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            await proc.wait()


async def pause(stop, seconds):
    try:
        await asyncio.wait_for(stop.wait(), seconds)
    except TimeoutError:
        pass
