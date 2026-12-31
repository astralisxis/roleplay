import json
import time

import httpx
from pydantic import ValidationError


def retryable(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (408, 429, 500, 502, 503, 504)
    # A new completion may correct a malformed structured answer.
    return isinstance(
        exc,
        (
            TimeoutError,
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
            ValidationError,
            json.JSONDecodeError,
        ),
    )


def usage_metadata(usage, model):
    result = {
        k: usage[k]
        for k in ("prompt_tokens", "completion_tokens")
        if type(usage.get(k)) is int and 0 <= usage[k] < 2**63
    }
    rates = model.get("cost", {})
    raw = usage.get("cost")
    if type(raw) in (float, int) and 0 <= raw < 1e100:
        result.update(cost=raw, cost_source="provider")
    elif (
        len(result) == 2 and {"input_per_million", "output_per_million"} <= rates.keys()
    ):
        amount = (
            result["prompt_tokens"] * rates["input_per_million"]
            + result["completion_tokens"] * rates["output_per_million"]
        ) / 1_000_000
        result.update(cost=amount, cost_source="tariff")
    return result


def read_stream(response, publish, deadline):
    text, usage, reason = "", {}, None
    last = None
    for line in response.iter_lines():
        now = time.monotonic()
        if now >= deadline:
            raise TimeoutError("stream_timeout")
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            if not text.strip() or reason not in ("stop", "length"):
                raise ValueError("incomplete_stream")
            return text.strip(), usage, reason
        event = json.loads(data)
        if "error" in event:
            raise ValueError("stream_error")
        usage = event.get("usage") or usage
        for choice in event.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            reason = choice.get("finish_reason") or reason
            text += choice.get("delta", {}).get("content") or ""
            if len(text) > 131072:
                raise ValueError("oversize_stream")
        if text and (last is None or now - last >= 0.25):
            publish(text)
            last = now
    raise ValueError("incomplete_stream")


def complete(config, model, messages, publish=None):
    if model["adapter"] != "chat_completions" or not config.ai_url or not config.ai_key:
        raise RuntimeError("unconfigured")
    payload = {
        "model": model["remote_id"],
        "messages": messages,
        "max_tokens": int(model["limits"].get("output", 800)),
    }
    if publish:
        payload["stream"] = True
    start = time.monotonic()
    headers = {"Authorization": "Bearer " + config.ai_key.get_secret_value()}
    with httpx.Client(timeout=35, follow_redirects=False) as client:
        for attempt in range(2):
            with client.stream(
                "POST", config.ai_url, json=payload, headers=headers
            ) as response:
                if response.status_code in (429, 502, 503, 504) and not attempt:
                    time.sleep(0.5)
                    continue
                response.raise_for_status()
                if publish:
                    text, usage, reason = read_stream(response, publish, start + 80)
                else:
                    response.read()
                    data = response.json()
                    choice = data["choices"][0]
                    text = choice["message"]["content"].strip()
                    reason = choice.get("finish_reason", "stop")
                    usage = data.get("usage") or {}
                if not text or reason not in ("stop", "length"):
                    raise ValueError("invalid_completion")
                meta = usage_metadata(usage, model)
                meta.update(
                    elapsed_ms=round((time.monotonic() - start) * 1000),
                    retries=attempt,
                    finish_reason=reason,
                    streamed=bool(publish),
                )
                return text, meta
