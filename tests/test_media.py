from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from conftest import admin, login
from fastapi import HTTPException
from PIL import Image
from pydantic import SecretStr

from app import media

API = "/api/v1/"


def test_portrait_review(env, tmp_path):
    client, c, _ = env
    c.media_storage_dir = tmp_path
    user, other = login(env), login(env, 900)
    owner, _ = admin(env)
    path = API + "media/images/upload"

    def upload(data):
        return client.post(
            path, headers=user, files={"file": ("a.png", data, "image/png")}
        )

    assert upload(b"broken").status_code == 422
    data = BytesIO()
    Image.new("RGB", (20, 20)).save(data, "PNG")
    asset = upload(data.getvalue()).json()["id"]
    url = API + "media/assets/" + asset
    review = API + "admin/media/" + asset
    assert client.get(url, headers=user).headers["content-type"] == "image/jpeg"
    assert client.get(url, headers=other).status_code == 404
    assert client.get(review + "/preview", headers=user).status_code == 403
    assert client.get(review + "/preview", headers=owner).content.startswith(
        b"\xff\xd8"
    )
    body = dict(
        name="One",
        description="Story",
        opening="Hello",
        visibility="public",
        image_asset_id=asset,
    )
    assert client.post(API + "characters", headers=other, json=body).status_code == 422
    assert client.post(API + "characters", headers=user, json=body).status_code == 200

    def publish():
        return client.patch(
            API + "admin/characters/1",
            headers=owner,
            json={"version": 1, "status": "published", "reason": "reviewed"},
        )

    assert publish().json()["detail"] == "image_not_approved"
    assert (
        client.patch(
            review, headers=owner, json={"status": "approved", "reason": "checked"}
        ).status_code
        == 200
    )
    assert client.get(url, headers=other).status_code == 404
    assert publish().status_code == 200
    assert client.get(url, headers=other).status_code == 200
    assert client.delete(API + "users/me", headers=user).status_code == 200
    assert client.get(url, headers=other).status_code == 404
    media.purge_one(client.app.state.pool, c)
    assert not list(tmp_path.iterdir())


def test_late_media_after_deletion(env, tmp_path):
    client, c, _ = env
    c.media_storage_dir = tmp_path
    h = login(env)
    uid = client.get(API + "users/me", headers=h).json()["id"]
    request = SimpleNamespace(app=client.app)
    key = media.begin_asset(request, uid, "audio_output", "test")
    assert client.delete(API + "users/me", headers=h).status_code == 200
    with pytest.raises(HTTPException):
        media.finish_asset(request, key, b"late", ".mp3")
    media.fail_asset(request, key)
    with pytest.raises(HTTPException):
        media.begin_asset(request, uid, "image", "test")
    with client.app.state.pool.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM media_assets WHERE status!='deleting'"
        ).fetchone()
    assert not list(tmp_path.iterdir())


def test_voice_settings_cost_and_privacy(env, tmp_path, monkeypatch):
    client, c, _ = env
    c.media_storage_dir = tmp_path
    c.tts_model = c.stt_model = "demo"
    c.media_api_key = SecretStr("test")
    c.tts_voice = "one"
    c.tts_voices = "one,two"
    c.stt_endpoint = "https://example.test/stt"
    c.tts_endpoint = "https://example.test/tts"
    user, other = login(env), login(env, 555)
    assert client.get(API + "media/config", headers=user).json()["voices"] == [
        "one",
        "two",
    ]
    for patch in [{"theme": "dark"}, {"voice": "two", "speech_enabled": True}]:
        settings = client.patch(API + "users/me", headers=user, json=patch).json()[
            "settings"
        ]
    assert settings["theme"] == "dark" and settings["voice"] == "two"
    url = API + "media/speech"
    assert (
        client.post(
            url, headers=user, json={"voice": "unknown", "text": "Hello"}
        ).status_code
        == 422
    )

    def respond(req):
        if req.url.path == "/stt":
            return httpx.Response(
                200, json={"text": "Hello", "usage": {"cost": "0.02"}}
            )
        return httpx.Response(
            200,
            content=b"ID3audio",
            headers={"x-usage-cost": "0.03", "content-type": "audio/mpeg"},
        )

    factory = httpx.Client
    monkeypatch.setattr(
        media,
        "httpx",
        SimpleNamespace(
            Client=lambda **kw: factory(transport=httpx.MockTransport(respond), **kw)
        ),
    )
    result = client.post(
        API + "media/transcribe",
        headers=user,
        files={"file": ("a.webm", b"recording", "audio/webm;codecs=opus")},
    )
    assert result.json()["text"] == "Hello"
    key = client.post(url, headers=user, json={"voice": "two", "text": "Hello"}).json()[
        "id"
    ]
    assert client.get(API + "media/assets/" + key, headers=other).status_code == 404
    assert client.get(API + "media/assets/" + key, headers=user).content == b"ID3audio"
    assert client.get(API + "users/me", headers=user).json()["balance"] == 2
    with client.app.state.pool.connection() as db:
        assert (
            db.execute("SELECT sum(cost)*100 AS cents FROM media_assets").fetchone()[
                "cents"
            ]
            == 5
        )
