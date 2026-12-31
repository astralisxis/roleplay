from io import BytesIO
from uuid import uuid4

import pytest
from conftest import admin, login
from PIL import Image
from psycopg import sql

from app import gateway, metering, worker
from app.snapshot import backup, restore


def test_snapshot_roundtrip(env, tmp_path, monkeypatch):
    client, c, _ = env
    c.media_storage_dir = tmp_path / "original"
    h = login(env)
    a, _ = admin(env)
    root = "/api/v1/"
    client.put(
        root + "admin/models",
        headers=a,
        json=dict(name="model", remote_id="test", enabled=True),
    )
    client.post(
        root + "characters",
        headers=h,
        json=dict(name="R", description="D", opening="Intro"),
    )
    client.post(root + "chats", headers=h, json=dict(character_id=1, model_id=1))
    client.post(
        root + "branches/1/generate",
        headers=h,
        json=dict(text="Тест", key=str(uuid4())),
    )
    monkeypatch.setattr(gateway, "complete", lambda *_: ("Ответ", {}))
    pool = client.app.state.pool
    assert client.patch(
        root + "admin/users/1/segments",
        headers=a,
        json=dict(segments=["beta"], reason="backup test"),
    ).is_success
    with metering.measure(pool, "builder", "test") as usage:
        usage.update(cost=0.025, cost_source="provider")
    assert worker.run_one(pool, c)
    image = BytesIO()
    Image.new("RGB", (64, 64)).save(image, "PNG")
    assert (
        client.post(
            root + "media/images/upload",
            headers=h,
            files={"file": ("portrait.png", image.getvalue(), "image/png")},
        ).status_code
        == 200
    )
    snapshot = tmp_path / "test.rpsnapshot"
    target = "restore_" + uuid4().hex
    other = c.model_copy(update={"media_storage_dir": tmp_path / "recovered"})
    with pool.connection() as db:
        backup(db, c, snapshot)
        with pytest.raises(ValueError, match="empty dedicated"):
            restore(db, other, snapshot)
            assert db.execute("SELECT model_segments FROM users").fetchone()[
                "model_segments"
            ] == ["beta"]
            assert db.execute(
                "SELECT cost=0.025 AND NOT failed AS ok FROM service_usage WHERE service='builder'"
            ).fetchone()["ok"]
        with db.transaction(force_rollback=True):
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(target)))
            db.execute(
                sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(target))
            )
            restore(db, other, snapshot)
            assert db.execute(
                "SELECT balance,ledger,held FROM reconciliation"
            ).fetchone() == dict(balance=1, ledger=1, held=0)
            assert (
                db.execute("SELECT content FROM messages ORDER BY id DESC").fetchone()[
                    "content"
                ]
                == "Ответ"
            )
            assert not db.execute("SELECT 1 FROM sessions").fetchone()
            assert (
                db.execute(
                    "INSERT INTO users(telegram_id,name) VALUES(234,'Test') RETURNING id"
                ).fetchone()["id"]
                == 2
            )
            name = db.execute("SELECT storage_key FROM media_assets").fetchone()[
                "storage_key"
            ]
            assert (other.media_storage_dir / name).read_bytes() == (
                c.media_storage_dir / name
            ).read_bytes()
