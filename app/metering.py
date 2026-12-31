"""Independent operational costs. Never retain prompts, replies or account IDs."""

import time
from contextlib import contextmanager

from . import gateway


@contextmanager
def measure(pool, service, model):
    usage = {}
    start = time.monotonic()
    failed = True
    try:
        yield usage
        failed = False
    finally:
        elapsed = round((time.monotonic() - start) * 1000)
        with pool.connection() as db:
            db.execute(
                """INSERT INTO service_usage(service,model,elapsed_ms,failed,cost,source,input_tokens,output_tokens)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    service,
                    model,
                    elapsed,
                    failed,
                    usage.get("cost"),
                    usage.get("cost_source"),
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                ),
            )


def complete(pool, service, config, model, messages):
    with pool.connection() as db:
        price = db.execute(
            "SELECT cost FROM ai_models WHERE adapter=%s AND remote_id=%s",
            (model["adapter"], model["remote_id"]),
        ).fetchone()
    if price:
        model = model | price
    with measure(pool, service, model["remote_id"]) as usage:
        text, metadata = gateway.complete(config, model, messages)
        usage.update(metadata)
        return text
