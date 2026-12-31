from psycopg.types.json import Jsonb

from . import gateway, retrieval
from .memory import lock_story_user
from .wallet import post


def rollback(db, bid, first):
    db.execute(
        "UPDATE messages SET active=false WHERE branch_id=%s AND id>=%s", (bid, first)
    )
    db.execute(
        "DELETE FROM memories WHERE branch_id=%s AND source_id>=%s", (bid, first)
    )
    db.execute(
        "DELETE FROM branch_summaries WHERE branch_id=%s AND source_id>=%s",
        (bid, first),
    )
    db.execute(
        "DELETE FROM relationship_events WHERE branch_id=%s AND source_id>=%s",
        (bid, first),
    )
    db.execute(
        "DELETE FROM memory_jobs WHERE branch_id=%s AND source_id>=%s", (bid, first)
    )
    saved = db.execute(
        "SELECT state FROM branch_summaries WHERE branch_id=%s ORDER BY source_id DESC LIMIT 1",
        (bid,),
    ).fetchone()
    state = saved["state"] if saved else {}
    db.execute("UPDATE story_branches SET state=%s WHERE id=%s", (Jsonb(state), bid))
    db.execute(
        "UPDATE relationship_states SET levels=%s WHERE branch_id=%s",
        (Jsonb(state.get("relationships", {})), bid),
    )


def release(db, jid, code, attempt=None):
    attempt_guard = " AND attempts=%s" if attempt is not None else ""
    args = ["cancelled" if code == "cancelled" else "failed", code, jid]
    if attempt is not None:
        args.append(attempt)
    job = db.execute(
        """UPDATE generation_jobs SET status=%s,finished_at=now(),error=%s,payload='{}',preview='',lease_until=NULL,
        cost=CASE WHEN status='pending' AND attempts=0 THEN 0 ELSE cost END
        WHERE id=%s AND status IN ('pending','running')"""
        + attempt_guard
        + " RETURNING user_id",
        args,
    ).fetchone()
    if not job:
        return False
    uid = job["user_id"]
    db.execute(
        "UPDATE token_reservations SET status='released' WHERE job_id=%s", (jid,)
    )
    db.execute("UPDATE token_accounts SET reserved=reserved-1 WHERE user_id=%s", (uid,))
    post(db, uid, 0, "release", code, str(jid), "release:" + str(jid))
    return True


def finish(db, job, text, meta, moderate=False):
    bid, uid, jid = job["branch_id"], job["user_id"], job["id"]
    lock_story_user(db, uid)
    db.execute("SELECT 1 FROM story_branches WHERE id=%s FOR UPDATE", (bid,))
    if not db.execute(
        "SELECT 1 FROM generation_jobs WHERE id=%s AND status='running' AND attempts=%s FOR UPDATE",
        (jid, job["attempts"]),
    ).fetchone():
        return
    if not db.execute(
        "SELECT 1 FROM token_reservations WHERE job_id=%s AND status='reserved' AND expires>now()",
        (jid,),
    ).fetchone():
        db.execute(
            "UPDATE generation_jobs SET metadata=%s WHERE id=%s", (Jsonb(meta), jid)
        )
        release(db, jid, "expired")
        return
    if not db.execute(
        "SELECT 1 FROM available_models WHERE user_id=%s AND id=%s FOR SHARE",
        (uid, job["model_id"]),
    ).fetchone():
        db.execute(
            "UPDATE generation_jobs SET metadata=%s WHERE id=%s", (Jsonb(meta), jid)
        )
        release(db, jid, "model_unavailable")
        return
    if job["payload"]["replace"]:
        rollback(db, bid, job["payload"]["replace"])
    mid = db.execute(
        "INSERT INTO messages(branch_id,role,content,generation_id) VALUES(%s,'assistant',%s,%s) RETURNING id",
        (bid, text, jid),
    ).fetchone()["id"]
    db.execute("UPDATE token_accounts SET reserved=reserved-1 WHERE user_id=%s", (uid,))
    post(db, uid, -1, "spend", job["kind"], str(jid), "spend:" + str(jid))
    db.execute(
        "UPDATE token_reservations SET status='confirmed' WHERE job_id=%s", (jid,)
    )
    db.execute(
        "UPDATE generation_jobs SET status='done',metadata=%s,payload='{}',preview='',lease_until=NULL,finished_at=now() WHERE id=%s",
        (Jsonb(meta), jid),
    )
    db.execute("UPDATE story_branches SET updated_at=now() WHERE id=%s", (bid,))
    if moderate:
        db.execute("INSERT INTO moderation_jobs(message_id) VALUES(%s)", (mid,))
    db.execute("INSERT INTO memory_jobs(branch_id,source_id) VALUES(%s,%s)", (bid, mid))
    db.execute(
        "INSERT INTO analytics_events(user_id,event) VALUES(%s,'response_saved')",
        (uid,),
    )


def run_one(pool, config):
    with pool.connection() as db, db.transaction():
        exhausted = db.execute(
            "SELECT id,attempts FROM generation_jobs WHERE status='running' AND lease_until<=now() AND attempts>=3 ORDER BY lease_until LIMIT 1 FOR UPDATE SKIP LOCKED"
        ).fetchone()
        if exhausted:
            release(db, exhausted["id"], "lease_exhausted", exhausted["attempts"])
            return True
        expired = db.execute(
            "SELECT job_id FROM token_reservations WHERE status='reserved' AND expires<=now() ORDER BY expires LIMIT 1"
        ).fetchone()
        if expired:
            release(db, expired["job_id"], "expired")
            return True
        job = db.execute("""UPDATE generation_jobs SET status='running',preview='',lease_until=now()+interval '90 seconds',attempts=attempts+1
            WHERE id=(SELECT id FROM generation_jobs WHERE status='pending' OR (status='running' AND lease_until<=now() AND attempts<3)
            ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *""").fetchone()
        if not job:
            return False
        model = db.execute(
            "SELECT * FROM available_models WHERE id=%s AND user_id=%s",
            (job["model_id"], job["user_id"]),
        ).fetchone()
    try:
        if not model:
            with pool.connection() as db, db.transaction():
                release(db, job["id"], "model_unavailable", job["attempts"])
                db.execute(
                    "UPDATE generation_jobs SET cost=0 WHERE id=%s AND attempts=1 AND error='model_unavailable'",
                    (job["id"],),
                )
            return True

        def preview(text):
            with pool.connection() as conn:
                updated = conn.execute(
                    """UPDATE generation_jobs SET preview=%s WHERE id=%s
                    AND status='running' AND attempts=%s AND lease_until>now()""",
                    (text, job["id"], job["attempts"]),
                )
                if not updated.rowcount:
                    raise RuntimeError("cancelled_or_expired")

        cap = model["limits"].get("output", 800)
        length = job["payload"].get("response_length", "normal")
        model["limits"]["output"] = max(16, cap // 3) if length == "short" else cap
        kwargs = {"publish": preview} if model["capabilities"].get("streaming") else {}
        if job["payload"].get("retrieval"):
            retrieval.rerank(pool, config, job)
            with pool.connection() as db:
                if not db.execute(
                    "SELECT 1 FROM generation_jobs WHERE id=%s AND attempts=%s AND status='running' AND lease_until>now()",
                    (job["id"], job["attempts"]),
                ).fetchone():
                    return True
        text, meta = gateway.complete(
            config, model, job["payload"]["messages"], **kwargs
        )
        if not text.strip():
            raise ValueError("empty")
        with pool.connection() as db, db.transaction():
            meta["provider"] = model["capabilities"].get("provider") or model["adapter"]
            finish(db, job, text, meta, bool(config.moderation_remote_id))
    except Exception as exc:
        with pool.connection() as db, db.transaction():
            release(db, job["id"], type(exc).__name__, job["attempts"])
    return True
