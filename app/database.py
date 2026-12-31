from hashlib import sha256

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import ROOT


def new_pool(settings):
    return ConnectionPool(
        settings.database_url.get_secret_value(),
        open=False,
        min_size=1,
        max_size=12,
        timeout=5,
        kwargs={"row_factory": dict_row, "connect_timeout": 4, "autocommit": True},
    )


def migrate(conn):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(40786911)")
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
            name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())""")
        applied = {
            r["name"]: r["checksum"]
            for r in conn.execute("SELECT * FROM schema_migrations")
        }
        files = sorted((ROOT / "migrations").glob("*.sql"))
        if not files or sorted(applied) != [f.name for f in files[: len(applied)]]:
            raise RuntimeError("Migration sequence mismatch")
        for file in files:
            sql = file.read_text(encoding="utf8")
            checksum = sha256(sql.encode()).hexdigest()
            if file.name in applied:
                if applied[file.name] != checksum:
                    raise RuntimeError("Changed migration: " + file.name)
                continue
            conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migrations(name,checksum) VALUES(%s,%s)",
                (file.name, checksum),
            )
