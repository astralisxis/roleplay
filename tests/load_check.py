"""Explicit local concurrency check; isolated schema and no network inference."""

from concurrent.futures import ThreadPoolExecutor
from math import ceil
from time import perf_counter
from uuid import uuid4

from conftest import login

from app import gateway, worker


def test_burst_and_replays(env, monkeypatch):
    client, config, _ = env
    assert config.environment == "test" and not config.tunnel_enabled
    count = 16
    config.start_tokens = count
    config.max_parallel_generations = count
    user = login(env)
    pool = client.app.state.pool
    with pool.connection() as db:
        db.execute(
            "INSERT INTO ai_models(name,adapter,remote_id,enabled) VALUES('load','chat_completions','load',true)"
        )

    def post(url, data):
        response = client.post("/api/v1/" + url, headers=user, json=data)
        assert response.is_success, response.text
        return response.json()

    post("characters", dict(name="R", description="D", opening="Intro"))
    attempts = []
    for idx in range(count):
        branch = post(
            "chats" if not idx else "chats/1/branches", dict(character_id=1, model_id=1)
        )
        attempts.append((branch["id"], dict(key=str(uuid4()), text=f"turn {idx}")))

    def send(item):
        bid, data = item
        started = perf_counter()
        result = post(f"branches/{bid}/generate", data)
        assert result["branch_id"] == bid
        return result["id"], (perf_counter() - started) * 1000

    def answer(config, model, messages):
        return "reply " + messages[-1]["content"], dict(
            cost=0.002, cost_source="provider"
        )

    monkeypatch.setattr(gateway, "complete", answer)
    with ThreadPoolExecutor(max_workers=8) as clients:
        results = list(clients.map(send, [item for item in attempts for _ in range(2)]))
        assert len({jid for jid, _ in results}) == count
        with pool.connection() as db:
            assert db.execute(
                "SELECT reserved,held FROM reconciliation"
            ).fetchone() == dict(reserved=count, held=count)
        with ThreadPoolExecutor(max_workers=4) as consumers:
            tasks = [
                consumers.submit(worker.run_one, pool, config) for _ in range(count)
            ]
            replay = list(clients.map(send, attempts))
            assert all(task.result() for task in tasks)
        assert [jid for jid, _ in replay] == [jid for jid, _ in results[::2]]
    with pool.connection() as db:
        assert db.execute(
            "SELECT balance,ledger,reserved,held FROM reconciliation"
        ).fetchone() == dict(balance=0, ledger=0, reserved=0, held=0)
        assert (
            db.execute(
                "SELECT count(*) AS n FROM generation_metrics WHERE success"
            ).fetchone()["n"]
            == count
        )
        assert (
            db.execute(
                "SELECT count(*) AS n FROM messages WHERE role='assistant'"
            ).fetchone()["n"]
            == count
        )
        assert (
            db.execute(
                "SELECT count(*) AS n FROM token_transactions WHERE kind='spend'"
            ).fetchone()["n"]
            == count
        )
    latencies = sorted(ms for _, ms in results + replay)

    def pct(p):
        return round(latencies[ceil(p * len(latencies)) - 1])

    print(
        f"{len(latencies)} requests / {count} answers; enqueue p50 {pct(0.5)} ms, p95 {pct(0.95)} ms"
    )
