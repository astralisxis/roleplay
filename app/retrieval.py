"""Hybrid ranking of branch-local facts captured when the turn was enqueued."""

import hashlib
import json
import logging
import math

import httpx

from . import gateway, metering

log = logging.getLogger("uvicorn.error")


def normalized(values):
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= 4096
        or not all(type(x) in (int, float) for x in values)
    ):
        raise ValueError("invalid_embedding")
    length = math.hypot(*values)
    if not math.isfinite(length) or not length:
        raise ValueError("invalid_embedding")
    return [v / length for v in values]


def embed(config, texts):
    response = httpx.post(
        config.embedding_url,
        timeout=4,
        follow_redirects=False,
        headers={"Authorization": "Bearer " + config.embedding_key.get_secret_value()},
        json={"model": config.embedding_model, "input": texts},
    )
    response.raise_for_status()
    body = response.json()
    data = sorted(body["data"], key=lambda r: r["index"])
    if [d["index"] for d in data] != list(range(len(texts))):
        raise ValueError("invalid_indices")
    usage = body.get("usage") or {}
    return [normalized(d["embedding"]) for d in data], usage


def rerank(pool, config, job):
    payload = job["payload"]
    request = payload.get("retrieval")
    if not request or not config.embedding_model or not config.memory_enabled:
        return
    model = hashlib.sha256(
        (config.embedding_url + "\n" + config.embedding_model).encode()
    ).hexdigest()
    bid = job["branch_id"]
    with pool.connection() as db:
        rows = db.execute(
            """SELECT m.id,m.kind,m.content,m.pinned,m.importance,v.embedding,
          1/(1+greatest(0,extract(epoch FROM now()-m.created_at))/604800)::float8 AS freshness,
          ts_rank(to_tsvector('russian',m.content),plainto_tsquery('russian',%s)) AS lexical
          FROM memories m LEFT JOIN memory_vectors v ON v.memory_id=m.id AND v.model=%s
          WHERE m.branch_id=%s AND m.id=ANY(%s) ORDER BY array_position(%s::bigint[],m.id)""",
            (request["query"], model, bid, request["ids"], request["ids"]),
        ).fetchall()
    if not rows:
        message = payload["messages"][1]
        context = json.loads(message["content"])
        context["memories"] = []
        message["content"] = json.dumps(context, ensure_ascii=False)
        return
    fresh = [r for r in rows if r["embedding"] is None][:16]
    try:
        with metering.measure(pool, "embedding", config.embedding_model) as usage:
            (query, *vectors), raw = embed(
                config, [request["query"]] + [r["content"] for r in fresh]
            )
            if not isinstance(raw, dict):
                raise ValueError("invalid_usage")
            usage.update(gateway.usage_metadata(raw, {}))
            if any(len(v) != len(query) for v in vectors):
                raise ValueError("invalid_dimensions")
    except (httpx.HTTPError, KeyError, ValueError, TypeError, OverflowError):
        log.warning("Memory embeddings unavailable; using lexical ranking")
        return
    if fresh:
        with pool.connection() as db, db.transaction():
            for row, vector in sorted(
                zip(fresh, vectors, strict=True), key=lambda pair: pair[0]["id"]
            ):
                saved = db.execute(
                    """INSERT INTO memory_vectors(memory_id,model,embedding)
                    SELECT id,%s,%s FROM memories WHERE id=%s AND branch_id=%s AND content=%s FOR SHARE
                    ON CONFLICT(memory_id) DO UPDATE SET model=excluded.model,embedding=excluded.embedding""",
                    (model, vector, row["id"], bid, row["content"]),
                )
                if saved.rowcount:
                    row["embedding"] = vector

    def score(row):
        vector = row["embedding"] or []
        similarity = (
            sum(x * y for x, y in zip(query, vector, strict=True))
            if len(vector) == len(query)
            else 0
        )
        weight = (
            similarity
            + min(0.35, row["lexical"] * 4)
            + 0.04 * row["importance"]
            + 0.05 * row["freshness"]
        )
        return row["pinned"], weight

    message = payload["messages"][1]
    context = json.loads(message["content"])
    budget = len(json.dumps(context["memories"], ensure_ascii=False).encode()) - 2
    picked = []
    for row in sorted(rows, key=score, reverse=True):
        fact = {"kind": row["kind"], "content": row["content"]}
        cost = len(json.dumps(fact, ensure_ascii=False).encode()) + (2 if picked else 0)
        if cost <= budget:
            picked.append(fact)
            budget -= cost
        if len(picked) == 10:
            break
    context["memories"] = picked
    message["content"] = json.dumps(context, ensure_ascii=False)
