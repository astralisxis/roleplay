"""Explicit opt-in: python -m pytest tests/browser_check.py (requires built UI and Chromium)."""

import json
import socket
import subprocess
import threading
import time

import pyotp
import uvicorn
from conftest import signed

from app.config import ROOT
from app.server import create_app


def test_owner_to_wallet(env, tmp_path):
    client, config, password = env
    assert config.environment == "test" and not config.tunnel_enabled
    config.ai_url = "https://example.invalid/v1"
    config.ai_key = "test-only"
    config.start_tokens = 0
    config.terms_url = "https://example.invalid/terms"
    with client.app.state.pool.connection() as db, db.transaction():
        db.execute("UPDATE token_packages SET stars=17 WHERE tokens=100")
        db.execute(
            "INSERT INTO ai_models(name,remote_id,adapter,enabled) VALUES('StoryTest','story','chat_completions',true)"
        )
        db.execute("INSERT INTO users(telegram_id,name) VALUES(777,'Автор теста')")
        db.execute(
            "INSERT INTO characters(author_id,name,description,visibility,status) VALUES(1,'Mira','A writer','public','published')"
        )
        db.execute(
            """INSERT INTO character_versions(character_id,version,author_id,profile) VALUES(1,1,1,'{"name":"Mira","opening":"Hello","language":"ru"}')"""
        )
    server = uvicorn.Server(
        uvicorn.Config(create_app(config), access_log=False, log_level="error")
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(150):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started
            if time.time() % 30 > 22:
                time.sleep(31 - time.time() % 30)
            body = {
                "url": "http://127.0.0.1:" + str(sock.getsockname()[1]),
                "password": password,
                "otp": pyotp.TOTP(config.owner_totp.get_secret_value()).now(),
                "initData": signed(config, 123),
                "output": str(tmp_path),
            }
            subprocess.run(
                ["node", "tests/browser_check.mjs"],
                cwd=ROOT,
                input=json.dumps(body).encode(),
                timeout=100,
                check=True,
            )
        finally:
            server.should_exit = True
            thread.join(12)
