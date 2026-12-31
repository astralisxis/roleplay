import hmac
import json
import secrets
import time
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
import pyotp
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.config import Settings
from app.server import create_app


@pytest.fixture
def env():
    url = Settings().database_url.get_secret_value()
    assert Settings().environment != "production"
    schema = "test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            password = secrets.token_urlsafe(24)
            config = Settings(
                _env_file=None,
                environment="test",
                database_url=make_conninfo(url, options="-csearch_path=" + schema),
                bot_token=secrets.token_urlsafe(),
                owner_totp=pyotp.random_base32(),
                owner_password_hash=PasswordHasher().hash(password),
                start_tokens=2,
                daily_tokens=1,
                webhook_secret=secrets.token_hex(20),
                terms_version="test1",
            )
            with TestClient(create_app(config)) as client:
                yield client, config, password
        finally:
            conn.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
            )


def signed(config, uid, age=0):
    data = {
        "auth_date": str(int(time.time()) - age),
        "user": json.dumps({"id": uid, "first_name": "Тест"}),
        "query_id": secrets.token_hex(8),
    }
    key = hmac.digest(
        b"WebAppData", config.bot_token.get_secret_value().encode(), "sha256"
    )
    data["hash"] = hmac.new(
        key, "\n".join(k + "=" + data[k] for k in sorted(data)).encode(), "sha256"
    ).hexdigest()
    return urlencode(data)


def login(env, uid=123, accept=True):
    client, c, _ = env
    r = client.post("/api/v1/auth/telegram", json={"initData": signed(c, uid)})
    assert r.status_code == 200, r.text
    headers = {"Authorization": "Bearer " + r.json()["token"]}
    if accept:
        assert (
            client.post(
                "/api/v1/users/me/consent",
                headers=headers,
                json={"accepted": True, "version": c.age_version},
            ).status_code
            == 200
        )
    return headers


def admin(env):
    client, c, pw = env
    body = {"password": pw, "code": pyotp.TOTP(c.owner_totp.get_secret_value()).now()}
    r = client.post("/api/v1/admin/auth", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, body
