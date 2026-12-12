#!/usr/bin/env python3
"""Measure one local model runtime candidate through the OpenAI-compatible API."""
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.error
import urllib.request


def request(base, key, path, body=None, method=None, timeout=3600):
    headers = {"Authorization": f"Bearer {key}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    value = urllib.request.Request(base + path, data=data, headers=headers, method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(value, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def metrics(base, key):
    status, body = request(base, key, "/metrics", timeout=30)
    result = {}
    if status == 200:
        for line in body.decode().splitlines():
            if line.startswith("llamaswap_") and not line.startswith("#"):
                try:
                    result[line.split("{")[0].split()[0]] = float(line.rsplit(" ", 1)[1])
                except ValueError:
                    pass
    return result


def prompt(target_words: int, marker: str) -> str:
    block = "alpha beta gamma delta epsilon zeta eta theta "
    return f"Stable benchmark prefix {marker}.\n" + (block * math.ceil(target_words / 8))


def timing(response: dict, elapsed: float) -> dict:
    values = response.get("timings", {}) or {}
    usage = response.get("usage", {}) or {}
    prompt_tokens = int(usage.get("prompt_tokens", values.get("prompt_n", 0)) or 0)
    completion_tokens = int(usage.get("completion_tokens", values.get("predicted_n", 0)) or 0)
    prompt_tps = float(values.get("prompt_per_second", 0) or 0)
    generation_tps = float(values.get("predicted_per_second", 0) or 0)
    return {
        "elapsed_seconds": elapsed,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "prompt_tps": prompt_tps,
        "generation_tps": generation_tps,
        "finish_reason": response.get("choices", [{}])[0].get("finish_reason"),
    }


def chat(base, key, model, messages, max_tokens=32):
    started = time.monotonic()
    status, raw = request(base, key, "/v1/chat/completions", {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    })
    elapsed = time.monotonic() - started
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"raw": raw.decode(errors="replace")}
    if status != 200:
        raise RuntimeError(f"chat HTTP {status}: {data}")
    message = data.get("choices", [{}])[0].get("message", {})
    if not (message.get("content") or message.get("reasoning_content")):
        raise RuntimeError("chat response has no text")
    return data, timing(data, elapsed), message


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("--base", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--prompt-words", type=int, default=32768)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    request(args.base, args.key, "/api/models/unload", method="POST", timeout=60)
    time.sleep(2)
    before = metrics(args.base, args.key)
    stable = prompt(args.prompt_words, "stable")
    first_messages = [
        {"role": "system", "content": "This is a deterministic performance test. Reply briefly."},
        {"role": "user", "content": stable + "\nReply with ready."},
    ]
    first_data, first, first_message = chat(args.base, args.key, args.model, first_messages)
    second_messages = [
        *first_messages,
        {"role": "assistant", "content": first_message.get("content") or first_message.get("reasoning_content")},
        {"role": "user", "content": "Reply with ready again."},
    ]
    second_data, second, _ = chat(args.base, args.key, args.model, second_messages)
    control_messages = [
        {"role": "system", "content": "Changed prefix for cache control. Reply briefly."},
        {"role": "user", "content": prompt(args.prompt_words, "changed") + "\nReply with ready."},
    ]
    _, control, _ = chat(args.base, args.key, args.model, control_messages)
    after = metrics(args.base, args.key)

    # llama.cpp timings.prompt_n normally reports newly evaluated prompt tokens.
    total_second = max(1, second["prompt_tokens"])
    evaluated_second = int((second_data.get("timings", {}) or {}).get("prompt_n", total_second) or total_second)
    reuse_ratio = max(0.0, min(1.0, 1.0 - evaluated_second / total_second))
    result = {
        "model": args.model,
        "functional_passed": True,
        "first": first,
        "second": second,
        "control": control,
        "prompt_tps": first["prompt_tps"] or (first["prompt_tokens"] / max(first["elapsed_seconds"], .001)),
        "generation_tps": first["generation_tps"] or (first["completion_tokens"] / max(first["elapsed_seconds"], .001)),
        "reuse_ratio": reuse_ratio,
        "second_evaluated_tokens": evaluated_second,
        "metrics_before": before,
        "metrics_after": after,
    }
    with open(args.output, "w") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
