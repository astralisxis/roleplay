import asyncio
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app import tunnel
from app.config import ROOT, Settings


def configuration(tmp_path, **changes):
    options = dict(
        environment="production",
        tunnel_enabled=True,
        tunnel_hostname="app.example.org",
        database_url="test",
        redis_url="test",
        bot_name="test",
        bot_token=secrets.token_hex(),
        owner_password_hash=secrets.token_hex(),
        owner_totp=secrets.token_hex(),
        webhook_secret=secrets.token_hex(),
        terms_url="https://example.org",
        privacy_url="https://example.org",
        support_url="https://example.org",
        ai_url="https://example.org/v1/chat/completions",
        ai_key=secrets.token_hex(),
        memory_remote_id="memory-model",
        terms_version="v1",
        age_version="v1",
        tunnel_token_file=tmp_path / "t.token",
    )
    return Settings(_env_file=None, **(options | changes))


def test_fail_closed(tmp_path):
    for change in [
        dict(tunnel_enabled=False),
        dict(tunnel_hostname="https://example.org/"),
        dict(host="0.0.0.0"),
        dict(port=20241),
        dict(tunnel_token_file=ROOT / "dist" / "t.token"),
        dict(environment="local"),
    ]:
        with pytest.raises(ValidationError):
            configuration(tmp_path, **change)


def test_origin_boundary(tmp_path):
    cfg = configuration(tmp_path)
    headers = {
        "host": cfg.tunnel_hostname,
        "cf-visitor": '{"scheme":"https"}',
        "cf-connecting-ip": "192.0.2.1",
    }
    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers=headers)
    assert tunnel.visitor(request, cfg) == "192.0.2.1"
    assert tunnel.visitor(request, SimpleNamespace(tunnel_enabled=False)) == "127.0.0.1"
    for change in [
        {"host": "example.org"},
        {"cf-visitor": '{"scheme":"http"}'},
        {"cf-connecting-ip": "not-an-ip"},
    ]:
        request.headers = headers | change
        with pytest.raises(HTTPException):
            tunnel.visitor(request, cfg)
    request.headers = headers
    request.client.host = "192.0.2.2"
    with pytest.raises(HTTPException):
        tunnel.visitor(request, cfg)


def test_connector_restarts_and_stops(tmp_path, monkeypatch):
    cfg = configuration(tmp_path)
    monkeypatch.setenv("BOT_TOKEN", secrets.token_hex())
    monkeypatch.setenv("TUNNEL_TOKEN", secrets.token_hex())
    connector = tunnel.Connector(cfg, "cloudflared")
    stop = asyncio.Event()
    processes = []

    class Child:
        def __init__(self, code):
            self.returncode = code

        def terminate(self):
            self.returncode = 0

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        assert "--token-file" in args and "--token" not in args
        assert not {"TUNNEL_TOKEN", "BOT_TOKEN"} & kwargs["env"].keys()
        processes.append(Child(1 if not processes else None))
        return processes[-1]

    async def pause(event, seconds):
        if len(processes) == 2:
            stop.set()

    monkeypatch.setattr(tunnel.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(tunnel, "pause", pause)
    monkeypatch.setattr(tunnel, "probe", AsyncMock(return_value=True))
    asyncio.run(connector.supervise(stop))
    assert [child.returncode for child in processes] == [1, 0]
    assert connector.process is None


def test_readiness(env):
    client, _, _ = env
    assert client.get("/ready").status_code == 200
    client.app.state.connector = SimpleNamespace(ready=AsyncMock(return_value=False))
    assert client.get("/ready").status_code == 503
    client.app.state.connector.ready.return_value = True
    assert client.get("/ready").status_code == 200
