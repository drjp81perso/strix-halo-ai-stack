#!/usr/bin/env python3
"""Run bounded, read-only cache-reuse diagnostics on an isolated test model."""
from __future__ import annotations

import argparse
import datetime
import fcntl
import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "benchmark-results/cache-diagnostic"
CHILDREN = []
TOKEN_NAMES = {"direct": "CACHE_DIAG_TOKEN", "webui": "OPENWEBUI_TOKEN"}


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.chmod(0o600)
    os.replace(temporary, path)


def environment(process=None, env_file=None) -> dict:
    """Read settings without changing the process or environment file."""
    result = {}
    path = Path(env_file) if env_file is not None else ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                result[key.strip()] = value.strip().strip('"').strip("'")
    inherited = dict(os.environ if process is None else process)
    for key, value in inherited.items():
        if str(value).strip() or key not in result:
            result[key] = value
    return result


SETTING_KEYS = {
    "test_model": ("CACHE_DIAG_TEST_MODEL", ""),
    "isolation": ("CACHE_DIAG_ISOLATION", "endpoint"),
    "working_model": ("CACHE_DIAG_WORKING_MODEL", ""),
    "direct_base": ("CACHE_DIAG_BASE", ""),
    "working_base": ("CACHE_DIAG_WORKING_BASE", ""),
    "webui_base": ("CACHE_DIAG_WEBUI_BASE", ""),
    "webui_chat_path": ("CACHE_DIAG_WEBUI_CHAT_PATH", "/api/chat/completions"),
    "prompt_words": ("CACHE_DIAG_PROMPT_WORDS", 4096),
    "request_timeout": ("CACHE_DIAG_REQUEST_TIMEOUT_SECONDS", 180),
    "max_seconds": ("CACHE_DIAG_MAX_SECONDS", 2400),
}


def settings(overrides=None, values=None, require_endpoints=True) -> dict:
    """Resolve job choices, process values, file values, and safe defaults."""
    overrides = overrides or {}
    values = environment() if values is None else values
    result = {}
    for field, (key, default) in SETTING_KEYS.items():
        if field in overrides and overrides[field] is not None:
            result[field] = overrides[field]
        else:
            result[field] = values.get(key) or default
    if not result["working_base"]:
        host = values.get("AI_BIND") or "127.0.0.1"
        port = values.get("AI_PORT") or "9292"
        result["working_base"] = f"http://{host}:{port}"
    if result["isolation"] not in ("endpoint", "model"):
        raise ValueError("CACHE_DIAG_ISOLATION must be endpoint or model")
    if result["webui_chat_path"] not in ("/api/chat/completions", "/api/v1/chat/completions"):
        raise ValueError("CACHE_DIAG_WEBUI_CHAT_PATH is not a supported chat API path")
    try:
        result["prompt_words"] = int(result["prompt_words"])
        result["request_timeout"] = float(result["request_timeout"])
        result["max_seconds"] = float(result["max_seconds"])
    except (ValueError, TypeError):
        raise ValueError("Diagnostic prompt size and timeouts must be numeric") from None
    result["long_run"] = bool(overrides.get("long_run", False))
    word_limit = 400000 if result["long_run"] else 16384
    if not 128 <= result["prompt_words"] <= word_limit:
        raise ValueError("Diagnostic prompt-words must be between 128 and 16384")
    if not 1 <= result["request_timeout"] <= (1800 if result["long_run"] else 300) or not 10 <= result["max_seconds"] <= 3600:
        raise ValueError("Diagnostic timeouts exceed bounded policy")
    for field in ("direct_base", "working_base", "webui_base"):
        if result[field]:
            result[field] = normalize_base(result[field])
    result["webui_base"] = result["webui_base"] or None
    if require_endpoints:
        for field in ("test_model", "working_model", "direct_base", "working_base"):
            if not result[field]:
                raise ValueError(f"Set {SETTING_KEYS[field][0]} or supply an explicit job selection")
    # Never load safety attestations from an environment variable.
    result["confirmed_isolation"] = bool(overrides.get("confirmed_isolation", False))
    result["confirmed_webui_isolation"] = bool(overrides.get("confirmed_webui_isolation", False))
    return result


def normalize_base(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Use an HTTP base URL without embedded credentials")
    if parsed.query or parsed.fragment or parsed.path.rstrip("/") not in ("", "/v1"):
        raise ValueError("Use the server base URL, with an optional /v1 suffix")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")


def endpoint_addresses(url: str) -> set:
    parsed = urllib.parse.urlsplit(normalize_base(url))
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    hosts = {parsed.hostname}
    try:
        hosts.update(item[4][0] for item in socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM))
    except socket.gaierror:
        pass
    # Wildcard listeners and loopback names identify the same local service.
    if hosts.intersection({"localhost", "127.0.0.1", "::1", "0.0.0.0", "::"}):
        hosts.add("local-listener")
    return {(host, port) for host in hosts}


def isolation_check(config: dict) -> None:
    if not config["test_model"] or config["test_model"] == config["working_model"]:
        raise ValueError("The test and working model IDs must differ")
    if config.get("isolation", "endpoint") == "endpoint" and endpoint_addresses(config["direct_base"]) & endpoint_addresses(config["working_base"]):
        raise ValueError("The diagnostic endpoint must not be the working gateway")
    if not config.get("confirmed_isolation"):
        raise ValueError("Confirm test-model residency and concurrent memory headroom")
    if config.get("webui_base") and not config.get("confirmed_webui_isolation"):
        raise ValueError("Confirm that Open WebUI routes this test model and all companion tasks away from the working model")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """Use an explicit endpoint and never follow authenticated redirects."""
    def __init__(self, base: str, token: str, timeout: float):
        self.base = normalize_base(base)
        self.token = token
        self.timeout = timeout
        self.opener = urllib.request.build_opener(NoRedirect())

    def call(self, path: str, body=None, request_id="", max_response_bytes=2 * 1024 * 1024) -> dict:
        if not isinstance(max_response_bytes, int) or isinstance(max_response_bytes, bool) or not 1 <= max_response_bytes <= 16 * 1024 * 1024:
            raise ValueError("Response limit must be between 1 byte and 16 MiB")
        headers = {"Accept": "application/json", "X-Cache-Diagnostic-ID": request_id}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, headers=headers, data=data)
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(max_response_bytes + 1)
                status = response.status
        except urllib.error.HTTPError as error:
            status = error.code
            raw = b""  # Do not save error bodies that may contain prompts or credentials.
        elapsed = time.monotonic() - started
        if len(raw) > max_response_bytes:
            raise ValueError("Response exceeded diagnostic size limit")
        try:
            value = json.loads(raw) if raw else {}
        except (ValueError, UnicodeDecodeError):
            value = {}
        return {"status": status, "seconds": round(elapsed, 4), "data": value}


def safe_counts(data: dict) -> dict:
    """Extract actual cache counters. Missing counters are not a cache miss."""
    timings = data.get("timings") or {}
    usage = data.get("usage") or {}
    cached = timings.get("cache_n")
    evaluated = timings.get("prompt_n")
    total = usage.get("prompt_tokens")
    if cached is None:
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    if evaluated is None and cached is not None and total is not None:
        evaluated = total - cached
    valid = lambda n: isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and n >= 0
    if not (valid(cached) and valid(evaluated)):
        return {"cache_evidence": "unavailable", "cached_tokens": None, "evaluated_tokens": None, "reuse_ratio": None}
    count = cached + evaluated
    return {
        "cache_evidence": "measured", "cached_tokens": cached, "evaluated_tokens": evaluated,
        "reuse_ratio": round(cached / count, 5) if count else None,
    }


def response_summary(result: dict, body: dict, label: str, request_id: str) -> dict:
    data = result["data"]
    if not isinstance(data, dict):
        data = {}
    choices = data.get("choices") or [{}]
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message") or {}
    return {
        "label": label, "request_id": request_id,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "http_status": result["status"], "seconds": result["seconds"],
        "response_model": data.get("model"), "finish_reason": choice.get("finish_reason"),
        "has_final_text": bool(message.get("content")),
        "system_hash": digest([m for m in body["messages"] if m["role"] == "system"]),
        "tool_schema_hash": digest(body.get("tools", [])),
        "messages_hash": digest(body["messages"]),
        **safe_counts(data),
    }


def catalog_ids(result: dict) -> list[str]:
    data = result.get("data", {})
    return [item["id"] for item in data.get("data", [])
            if isinstance(item, dict) and isinstance(item.get("id"), str)] if isinstance(data, dict) else []


def verified_model_id(configured: str, ids: list[str]) -> str:
    """Match exact IDs or one unambiguous provider-prefixed catalog entry."""
    if configured in ids:
        return configured
    matches = [value for value in ids if value and
               (configured.endswith("." + value) or value.endswith("." + configured))]
    if len(matches) != 1:
        raise ValueError("Model ID mapping is missing or ambiguous; use an exact catalog ID")
    return matches[0]


def running_models(client: Client) -> dict:
    result = client.call("/running")
    if result["status"] != 200 or not isinstance(result["data"], dict):
        raise RuntimeError("Shared-gateway residency observation is unavailable")
    rows = result["data"].get("running", [])
    if not isinstance(rows, list):
        raise RuntimeError("Shared-gateway residency format is unsupported")
    values = {}
    for row in rows:
        if isinstance(row, dict) and row.get("model"):
            values[row["model"]] = {"state": row.get("state"),
                                     "instance_hash": digest([row.get("cmd"), row.get("proxy")]),
                                     "ttl_seconds": row.get("ttl")}
        elif isinstance(row, str):
            values[row] = {"state": "unknown", "instance_hash": None}
    return values


def protect_working_model(client: Client, config: dict) -> dict:
    """Refuse a shared-gateway experiment while the protected model is resident."""
    if config.get("isolation", "endpoint") != "model":
        return {}
    values = running_models(client)
    if config["backend_working_model"] in values:
        raise RuntimeError("Protected working model is resident; shared-gateway test stopped before its next inference request")
    test = config.get("backend_test_model", config.get("test_model"))
    other = set(values) - {test}
    if other:
        raise RuntimeError("Other models are resident; refusing a shared-gateway test that could evict their cache")
    if test not in values:
        raise RuntimeError("Test model is not already resident; refusing to load or swap models")
    return values


def snapshot(client: Client, model_id=None, shared=False) -> dict:
    """Read properties for the test model only, without loading another model."""
    resident = running_models(client) if shared else {}
    if shared and model_id not in resident:
        return {"props_status": None, "slots_status": None, "slots": [],
                "test_model_resident": False, "resident_models": list(resident)}
    prefix = "/upstream/" + urllib.parse.quote(model_id, safe="") if shared else ""
    props = client.call(prefix + "/props")
    slots = client.call(prefix + "/slots")
    data = props["data"] if isinstance(props["data"], dict) else {}
    rows = slots["data"] if isinstance(slots["data"], list) else []
    return {
        "props_status": props["status"], "slots_status": slots["status"],
        "model_path_hash": digest(data["model_path"]) if data.get("model_path") else None,
        "build_info": data.get("build_info"), "total_slots": data.get("total_slots"),
        "is_sleeping": data.get("is_sleeping"), "test_model_resident": True,
        "resident_models": list(resident),
        "instance_hash": resident.get(model_id, {}).get("instance_hash"),
        "slots": [{key: row.get(key) for key in ("id", "id_task", "is_processing", "n_ctx", "n_tokens", "n_prompt_tokens", "n_prompt_tokens_processed", "n_prompt_tokens_cache")}
                  for row in rows if isinstance(row, dict)],
    }


class LogObserver:
    """Collect numeric test-model log events, not prompts or arbitrary log text."""
    def __init__(self, client, model_id, enabled):
        self.events = []
        self.status = "disabled"
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.client = client
        self.model_id = model_id
        if enabled:
            self.thread = threading.Thread(target=self.read, daemon=True)
            self.thread.start()

    def read(self):
        path = "/logs/stream/" + urllib.parse.quote(self.model_id, safe="") + "?no-history"
        headers = {"Accept": "text/event-stream"}
        if self.client.token:
            headers["Authorization"] = "Bearer " + self.client.token
        request = urllib.request.Request(self.client.base + path, headers=headers)
        try:
            with self.client.opener.open(request, timeout=max(60, self.client.timeout)) as stream:
                self.status = "connected"
                while not self.stop.is_set():
                    line = stream.readline(65536)
                    if not line:
                        break
                    text = line.decode(errors="replace")
                    event = log_event(text)
                    if event:
                        with self.lock:
                            self.events.append(event)
                            self.events = self.events[-512:]
        except Exception:
            self.status = "unavailable-or-ended"

    def copy(self):
        with self.lock:
            return {"status": self.status, "events": list(self.events)}

    def close(self):
        self.stop.set()


def log_event(text: str) -> dict:
    """Extract only cache counters and timing fields from a log line."""
    if text.startswith("data:"):
        text = text[5:].strip()
        try:
            value = json.loads(text)
            if isinstance(value, dict):
                text = str(value.get("message", value.get("line", "")))
            elif isinstance(value, str):
                text = value
        except ValueError:
            pass
    event = {}
    oversized = re.search(r"prompt state size ([\d.]+) MiB exceeds cache size limit ([\d.]+) MiB", text)
    evicted = re.search(r"removing oldest entry \(size = ([\d.]+) MiB", text)
    reduced = re.search(r"cache size limit reduced to ([\d.]+) MiB", text)
    if oversized:
        event.update(kind="oversized-cache-state", state_mib=float(oversized[1]), limit_mib=float(oversized[2]))
    elif evicted:
        event.update(kind="cache-entry-evicted", state_mib=float(evicted[1]))
    elif reduced:
        event.update(kind="cache-budget-reduced", limit_mib=float(reduced[1]))
    timing = re.search(r"(prompt eval|eval) time\s*=\s*([0-9.]+) ms /\s*(\d+) tokens", text)
    if timing:
        event.update(kind=timing[1], milliseconds=float(timing[2]), tokens=int(timing[3]))
    elif "selected slot" in text:
        event["kind"] = "slot-selection"
    elif not event and ("checkpoint" in text.lower() or "cache hit" in text.lower()):
        event["kind"] = "checkpoint-or-cache"
    elif "n_ctx_slot" in text:
        event["kind"] = "context-capacity"
    if event:
        for name, pattern in {"slot": r"id\s+(\d+)\s*\|", "task": r"task\s+(-?\d+)",
                              "n_tokens": r"n_tokens\s*=\s*(\d+)", "n_ctx_slot": r"n_ctx_slot\s*=\s*(\d+)"}.items():
            match = re.search(pattern, text)
            if match:
                event[name] = int(match[1])
        event["observed_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return event


def findings(attempts: list[dict]) -> list[dict]:
    results = []
    for stage in ("direct", "openwebui"):
        rows = {row["label"]: row for row in attempts if row.get("stage") == stage
                and row.get("http_status") == 200 and row.get("has_final_text")}
        if not rows:
            continue
        control = rows.get("follow-up", {})
        disrupted = rows.get("after-unrelated", {})
        ratio = control.get("reuse_ratio")
        after = disrupted.get("reuse_ratio")
        interrupted = any(
            row.get("before", {}).get("test_model_resident") is True and row.get("after", {}).get("test_model_resident") is False
            or row.get("before", {}).get("instance_hash") and row.get("after", {}).get("instance_hash")
            and row["before"]["instance_hash"] != row["after"]["instance_hash"]
            for row in rows.values()
        )
        if interrupted:
            results.append({"stage": stage, "finding": "model-residency-loss-observed", "reason": "The test model disappeared or changed process endpoint; this is not a clean slot-only cache test"})
        elif ratio is None or after is None:
            results.append({"stage": stage, "finding": "inconclusive", "reason": "Cache counters are unavailable or the request sequence did not complete"})
        elif ratio >= .8 and after < ratio - .3:
            results.append({"stage": stage, "finding": "cache-displacement-observed", "reason": "An unrelated synthetic request reduced reuse relative to the stable-prefix control"})
        elif ratio < .5:
            results.append({"stage": stage, "finding": "low-stable-prefix-reuse", "reason": "The uninterrupted follow-up re-evaluated most of its prefix"})
        elif ratio >= .8 and after >= .8:
            results.append({"stage": stage, "finding": "reuse-retained", "reason": "The stable-prefix control and interference test retained useful cache"})
        else:
            results.append({"stage": stage, "finding": "inconclusive", "reason": "Partial reuse does not establish stable cache retention"})
    direct = next((r for r in results if r["stage"] == "direct"), {})
    webui = next((r for r in results if r["stage"] == "openwebui"), {})
    if direct.get("finding") == "reuse-retained" and webui.get("finding") == "low-stable-prefix-reuse":
        results.append({"stage": "comparison", "finding": "openwebui-path-difference", "reason": "Direct reuse passed; the Open WebUI path did not. Inspect prompt filters and task routing"})
    return results


def prompt_budget(client: Client, body: dict, config: dict, before: dict) -> dict:
    """Tokenize the rendered synthetic prompt without evaluating it or changing KV cache."""
    prefix = "/upstream/" + urllib.parse.quote(config["backend_test_model"], safe="") if config.get("isolation") == "model" else ""
    rendered = client.call(prefix + "/apply-template", {"messages": body["messages"], "add_generation_prompt": True}, max_response_bytes=8 * 1024 * 1024)
    data = rendered.get("data")
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if rendered.get("status") != 200 or not isinstance(prompt, str):
        return {"evidence": "unavailable", "reason": "Rendered-template endpoint unavailable"}
    counted = client.call(prefix + "/tokenize", {"content": prompt, "add_special": True, "parse_special": True}, max_response_bytes=8 * 1024 * 1024)
    value = counted.get("data")
    tokens = value.get("tokens") if isinstance(value, dict) else None
    if counted.get("status") != 200 or not isinstance(tokens, list) or any(not isinstance(t, int) or isinstance(t, bool) for t in tokens):
        return {"evidence": "unavailable", "reason": "Tokenizer evidence unavailable"}
    capacities = [row["n_ctx"] for row in before.get("slots", []) if isinstance(row.get("n_ctx"), int) and row["n_ctx"] > 0]
    minimum = min(capacities) if capacities else None
    required = len(tokens) + body["max_tokens"]
    return {"evidence": "measured", "scope": "direct rendered request; no WebUI middleware",
            "prompt_tokens": len(tokens), "output_reserve": body["max_tokens"], "required_tokens": required,
            "minimum_slot_context": minimum, "fits": required <= minimum if minimum else None,
            "rendered_prompt_hash": digest(prompt)}


def test_sequence(client: Client, direct: Client, config: dict, stage: str, job: Path, report: dict, deadline: float, observer=None) -> bool:
    """Use identical synthetic request bodies across the two API paths."""
    marker = report["run_id"] + "-" + stage
    prefix = ("alpha beta gamma delta epsilon zeta eta theta\n" * (config["prompt_words"] // 8))
    messages = [
        {"role": "system", "content": "Diagnostic " + marker + ". Reply briefly without tools."},
        {"role": "user", "content": prefix + "\nConfirm readiness in one sentence."},
    ]
    model_id = config.get("backend_test_model", config["test_model"]) if stage == "direct" else config.get("webui_test_model", config["test_model"])
    base = {"model": model_id, "temperature": 0, "max_tokens": 128, "stream": False}
    path = "/v1/chat/completions" if stage == "direct" else config["webui_chat_path"]
    def send(label, value):
        check_cancel(job, deadline)
        body = dict(base, messages=value)
        if stage == "openwebui":
            # Do not enable tools, web search, or automatic tasks in the baseline.
            body["background_tasks"] = {"title_generation": False, "tags_generation": False, "follow_up_generation": False}
        rid = report["run_id"] + "-" + stage + "-" + label
        protect_working_model(direct, config)
        shared = config.get("isolation", "endpoint") == "model"
        before = snapshot(direct, config.get("backend_test_model"), shared)
        if any(row.get("is_processing") for row in before.get("slots", [])):
            raise RuntimeError("Test slot became busy; refusing to compete with another request")
        budget = prompt_budget(direct, body, config, before) if stage == "direct" else {"evidence": "unavailable", "reason": "WebUI middleware requires upstream prompt capture"}
        report.setdefault("prompt_budgets", []).append({"stage": stage, "label": label, **budget})
        atomic_json(job / "report.json", report)
        if budget.get("fits") is False:
            raise RuntimeError("Rendered prompt plus generation reserve exceeds measured slot capacity")
        if config.get("long_run") and budget.get("fits") is not True:
            raise RuntimeError("Long-context inference requires measured final prompt and slot capacity")
        check_cancel(job, deadline)
        client.timeout = min(config["request_timeout"], max(1, deadline - time.monotonic()))
        result = client.call(path, body, rid)
        summary = response_summary(result, body, label, rid)
        summary.update(stage=stage, before=before, after=snapshot(direct, config.get("backend_test_model"), shared))
        protect_working_model(direct, config)
        report["requests"].append(summary)
        if observer:
            report["test_model_log"] = observer.copy()
        atomic_json(job / "report.json", report)
        if before.get("model_path_hash") and summary["after"].get("model_path_hash") and before["model_path_hash"] != summary["after"]["model_path_hash"]:
            raise RuntimeError("The isolated service changed model identity during the request")
        if result["status"] != 200:
            raise RuntimeError(f"{stage} request {label} returned HTTP {result['status']}")
        data = result["data"]
        message = (data.get("choices") or [{}])[0].get("message", {}) if isinstance(data, dict) else {}
        if not message.get("content"):
            raise RuntimeError(f"{stage} request {label} did not return final text")
        return message["content"]
    first = send("cold-prefix", messages)
    follow = [*messages, {"role": "assistant", "content": first}, {"role": "user", "content": "Confirm readiness again."}]
    send("follow-up", follow)
    send("unrelated", [{"role": "user", "content": "Give a short title for a test conversation."}])
    send("after-unrelated", follow)
    changed = [{"role": "system", "content": "Changed early prefix " + marker + ". Reply briefly."}, messages[1]]
    if not config.get("long_run"):
        send("changed-prefix", changed)
    return True


def check_cancel(job: Path, deadline: float) -> None:
    if (job / "cancel").exists():
        raise InterruptedError("Diagnostic cancelled")
    if time.monotonic() >= deadline:
        raise TimeoutError("Diagnostic runtime limit reached")


def summarize_history(rows: list[dict], working_model=None, ttl_seconds=None) -> dict:
    """Classify retained working-model cache losses from numeric activity evidence."""
    usable = []
    all_rows = sorted([row for row in rows if isinstance(row, dict) and row.get("timestamp")],
                      key=lambda row: (row.get("timestamp"), row.get("id", 0)))
    for row in all_rows:
        tokens = row.get("tokens") or {}
        total = tokens.get("input_tokens")
        cached = tokens.get("cache_tokens")
        if working_model and row.get("model") != working_model:
            continue
        if any(not isinstance(n, (int, float)) or isinstance(n, bool) or not math.isfinite(n) for n in (total, cached)):
            continue
        if total <= 0 or cached < 0 or cached > total:
            continue
        usable.append({"id": row.get("id"), "model": row.get("model"), "timestamp": row.get("timestamp"),
                       "task": row.get("task"), "content_type": row.get("resp_content_type"),
                       "http_status": row.get("resp_status_code"),
                       "prompt_tokens": total, "cached_tokens": cached,
                       "evaluated_tokens": total - cached, "reuse_ratio": round(cached / total, 5),
                       "duration_ms": row.get("duration_ms")})
    long = [row for row in usable if row["prompt_tokens"] >= 32768 and row["http_status"] == 200]
    losses = []
    for current in [row for row in long if row["cached_tokens"] == 0]:
        index = next((i for i,row in enumerate(all_rows) if row.get("id") == current["id"]), None)
        if index is None:
            continue
        previous_same = next((row for row in reversed(all_rows[:index]) if row.get("model") == current["model"]), None)
        prior_index = next((i for i,row in enumerate(all_rows) if previous_same and row.get("id") == previous_same.get("id")), -1)
        intervening = all_rows[prior_index + 1:index]
        other_models = sorted({row.get("model") for row in intervening if row.get("model") and row.get("model") != current["model"]})
        previous_tokens = (previous_same or {}).get("tokens") or {}
        previous_input = previous_tokens.get("input_tokens")
        gap = None
        try:
            gap = (datetime.datetime.fromisoformat(current["timestamp"].replace("Z", "+00:00")) -
                   datetime.datetime.fromisoformat(previous_same["timestamp"].replace("Z", "+00:00"))).total_seconds()
        except (TypeError, ValueError, KeyError):
            pass
        candidates = []
        if other_models:
            candidates.append("model-switch-correlated")
        if isinstance(previous_input, (int, float)) and 0 < previous_input <= 2048:
            candidates.append("same-model-short-request")
        if gap is not None and isinstance(ttl_seconds, (int, float)) and ttl_seconds > 0 and gap >= ttl_seconds:
            candidates.append("ttl-expiry-candidate")
        if previous_input == 0:
            candidates.append("zero-token-lifecycle-event")
        if other_models:
            cause = "model-switch-correlated"
        elif isinstance(previous_input, (int, float)) and 0 < previous_input <= 2048:
            cause = "same-model-short-request"
        elif "ttl-expiry-candidate" in candidates:
            cause = "ttl-expiry-candidate"
        elif previous_input == 0:
            cause = "zero-token-lifecycle-event"
        else:
            cause = "unexplained"
        losses.append({"request_id": current["id"], "timestamp": current["timestamp"],
                       "prompt_tokens": current["prompt_tokens"], "cause": cause,
                       "candidate_causes": candidates, "classification": "correlation-only",
                       "ttl_seconds": ttl_seconds, "ttl_unknown": ttl_seconds is None,
                       "gap_seconds": gap, "previous_same_request": previous_same.get("id") if previous_same else None,
                       "previous_same_prompt_tokens": previous_input, "intervening_models": other_models})
    return {"ttl_seconds": ttl_seconds, "ttl_scope": "explicit or observed current model; historical TTL may differ",
            "usable_records": len(usable), "long_records": len(long),
            "long_records_above_90_percent_reuse": sum(row["reuse_ratio"] >= .9 for row in long),
            "long_records_without_cache": len(losses),
            "largest_prompt": max((row["prompt_tokens"] for row in usable), default=0),
            "loss_causes": {cause: sum(item["cause"] == cause for item in losses)
                            for cause in sorted({item["cause"] for item in losses})},
            "cache_loss_events": losses, "records": usable}


def passive_history(config: dict, token: str, pages=3) -> dict:
    """Read retained activity. Never send inference to the working model."""
    client = Client(config["direct_base"], token, 5)
    ids = catalog_ids(client.call("/v1/models"))
    model_id = verified_model_id(config["working_model"], ids)
    ttl = config.get("working_ttl_seconds")
    ttl_source = "explicit" if ttl is not None else "unknown"
    if ttl is None:
        try:
            observed = running_models(client).get(model_id, {}).get("ttl_seconds")
            if isinstance(observed, (int, float)) and observed >= 0 and math.isfinite(observed):
                ttl, ttl_source = observed, "current-residency"
        except RuntimeError:
            pass
    rows = []
    for page in range(1, pages + 1):
        path = "/api/metrics/activity?limit=100&page=" + str(page)
        result = client.call(path)
        if result["status"] != 200 or not isinstance(result["data"], dict):
            raise RuntimeError("Retained gateway activity is unavailable")
        batch = result["data"].get("data", [])
        rows.extend(row for row in batch if isinstance(row, dict))
        if not batch or page >= result["data"].get("total_pages", page):
            break
    return {"schema": 1, "working_model": model_id, "configuration_changed": False,
            "inference_performed": False,
            "ttl_source": ttl_source, "summary": summarize_history(rows, model_id, ttl)}


def execute(config: dict, job: Path, tokens: dict) -> dict:
    report = {"schema": 1, "run_id": job.name, "status": "running", "stage": "preflight", "requests": [], "findings": [], "configuration_changed": False, "limitations": ["A separate model does not prove the working model behaves identically", "Process restart cannot be excluded without a process-identity trace", "Companion-task scheduling requires a trace from the installed Open WebUI version"]}
    atomic_json(job / "report.json", report)
    observer = None
    deadline = time.monotonic() + config["max_seconds"]
    try:
        isolation_check(config)
        direct = Client(config["direct_base"], tokens.get("direct", ""), config["request_timeout"])
        health = direct.call("/health")
        catalog = direct.call("/v1/models")
        data = catalog["data"] if isinstance(catalog["data"], dict) else {}
        ids = [item.get("id") for item in data.get("data", [])]
        if health["status"] != 200 or catalog["status"] != 200:
            raise RuntimeError("The isolated test service is not ready")
        shared = config.get("isolation", "endpoint") == "model"
        config["backend_test_model"] = verified_model_id(config["test_model"], ids)
        if shared:
            config["backend_working_model"] = verified_model_id(config["working_model"], ids)
            if config["backend_test_model"] == config["backend_working_model"]:
                raise ValueError("Test and working identifiers resolve to the same backend model")
            report["initial_residency"] = protect_working_model(direct, config)
        elif ids != [config["backend_test_model"]]:
            raise ValueError("Use a dedicated test service that exposes only the exact test model ID")
        report["model_mapping"] = {"backend_test_model": config["backend_test_model"],
                                    "backend_working_model": config.get("backend_working_model")}
        report["test_service"] = snapshot(direct, config["backend_test_model"], shared)
        if not shared and report["test_service"].get("total_slots") is None:
            raise ValueError("The isolated service must expose /props so slot capacity can be checked")
        if any(row.get("is_processing") for row in report["test_service"]["slots"]):
            raise ValueError("The test model is busy. Wait for it to become idle")
        if config.get("long_run"):
            capacities = [slot.get("n_ctx", 0) for slot in report["test_service"]["slots"]]
            required = max(524288, int(config["prompt_words"] * 1.5 + 8320))
            if not capacities or min(capacities) < required:
                raise ValueError("Long-run test requires sufficient measured slot capacity and a resident test model")
        observer = LogObserver(direct, config["backend_test_model"], shared)
        report["stage"] = "direct"
        atomic_json(job / "report.json", report)
        test_sequence(direct, direct, config, "direct", job, report, deadline, observer)
        if config.get("webui_base"):
            check_cancel(job, deadline)
            report["stage"] = "openwebui"
            report["openwebui_scope"] = "API serialization/filter path only; browser-created task scheduling was not verified"
            atomic_json(job / "report.json", report)
            webui = Client(config["webui_base"], tokens.get("webui", ""), config["request_timeout"])
            catalog = webui.call("/api/models")
            if catalog["status"] != 200:
                raise RuntimeError("Open WebUI model catalog is unavailable")
            config["webui_test_model"] = verified_model_id(config["test_model"], catalog_ids(catalog))
            report["model_mapping"]["webui_test_model"] = config["webui_test_model"]
            test_sequence(webui, direct, config, "openwebui", job, report, deadline, observer)
            report["openwebui_scope"] = "API serialization/filter path only; browser-created task scheduling was not verified"
        else:
            report["openwebui_scope"] = "skipped: Open WebUI endpoint was not supplied"
        report["status"] = "complete"
    except InterruptedError:
        report["status"] = "cancelled"
    except Exception as error:
        report["status"] = "inconclusive"
        # Error strings are controlled here; never include remote bodies or tokens.
        report["error"] = type(error).__name__
        report["reason"] = str(error) if isinstance(error, (ValueError, RuntimeError, TimeoutError)) else "Transport failed. Check endpoint connectivity and credentials"
    finally:
        if observer:
            observer.close()
            report["test_model_log"] = observer.copy()
        report["findings"] = findings(report["requests"])
        capacities = [slot["n_ctx"] for row in report["requests"] for slot in row.get("after", {}).get("slots", []) if isinstance(slot.get("n_ctx"), (int, float))]
        report["capacity_scope"] = {
            "minimum_observed_slot_context": min(capacities) if capacities else None,
            "maximum_prompt_tokens_observed": max((row.get("cached_tokens", 0) or 0) + (row.get("evaluated_tokens", 0) or 0) for row in report["requests"]) if report["requests"] else 0,
            "representative_long_run": bool(config.get("long_run")),
            "note": "Small controls do not prove 460K-token cache restoration. Verify test-model capacity before a representative long run.",
        }
        report["completed_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        atomic_json(job / "report.json", report)
    return report


def start(config: dict) -> Path:
    config = settings(config)
    isolation_check(config)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    OUTPUT.chmod(0o700)
    job = OUTPUT / (datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
    job.mkdir(mode=0o700)
    atomic_json(job / "job.json", config)
    atomic_json(job / "report.json", {"run_id": job.name, "status": "queued", "configuration_changed": False})
    env = environment()
    with (job / "worker.log").open("w") as stream:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_worker", str(job)],
                                 stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
                                 env=env, start_new_session=True)
    CHILDREN.append(child)
    (job / "pid").write_text(str(child.pid))
    return job


def worker(job: Path) -> int:
    config = json.loads((job / "job.json").read_text())
    endpoint_lock = job.parent / ("endpoint-" + digest(normalize_base(config["direct_base"])) + ".lock")
    with endpoint_lock.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            atomic_json(job / "report.json", {"status": "inconclusive", "reason": "Another diagnostic owns this endpoint", "configuration_changed": False})
            return 1
        env = environment()
        signal.signal(signal.SIGTERM, lambda *_: (job / "cancel").touch())
        result = execute(config, job, {name: env.get(key, "") for name, key in TOKEN_NAMES.items()})
        return 0 if result["status"] == "complete" else 1


def build_parser():
    parser = argparse.ArgumentParser(description="Read-only asynchronous context-reuse diagnostic")
    sub = parser.add_subparsers(dest="command", required=True)
    launch = sub.add_parser("start")
    launch.add_argument("--test-model")
    launch.add_argument("--long-run", action="store_true")
    launch.add_argument("--isolation", choices=("endpoint", "model"))
    launch.add_argument("--direct-base")
    launch.add_argument("--working-model")
    launch.add_argument("--working-base")
    launch.add_argument("--confirm-isolated-service", action="store_true")
    launch.add_argument("--webui-base")
    launch.add_argument("--webui-chat-path", choices=("/api/chat/completions", "/api/v1/chat/completions"), default=None)
    launch.add_argument("--confirm-isolated-webui-routing", action="store_true")
    launch.add_argument("--prompt-words", type=int, default=None)
    launch.add_argument("--request-timeout", type=float, default=None)
    launch.add_argument("--max-seconds", type=float, default=None)
    history = sub.add_parser("history")
    history.add_argument("--pages", type=int, default=3)
    history.add_argument("--output", type=Path)
    history.add_argument("--ttl-seconds", type=float, help="Verified working-model TTL; omitted means unknown unless currently observable")
    for command in ("status", "report", "cancel", "_worker"):
        item = sub.add_parser(command)
        item.add_argument("job", type=Path)
        if command == "report":
            item.add_argument("--full", action="store_true", help="Print all request and slot evidence")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "start":
        overrides = {field: getattr(args, field, None) for field in SETTING_KEYS}
        overrides.update(long_run=args.long_run, confirmed_isolation=args.confirm_isolated_service,
                         confirmed_webui_isolation=args.confirm_isolated_webui_routing)
        try:
            config = settings(overrides)
            job = start(config)
        except ValueError as error:
            parser.error(str(error))
        print("DIAGNOSTIC_STARTED", job)
        print("No service or model configuration was changed.")
        return 0
    if args.command == "history":
        if not 1 <= args.pages <= 5:
            parser.error("history pages must be between 1 and 5")
        values = environment()
        config = settings(values=values)
        if args.ttl_seconds is not None:
            if not math.isfinite(args.ttl_seconds) or args.ttl_seconds < 0:
                parser.error("TTL must be a finite nonnegative number; zero disables expiry classification")
            config["working_ttl_seconds"] = args.ttl_seconds
        report = passive_history(config, values.get("CACHE_DIAG_TOKEN", ""), args.pages)
        if args.output:
            atomic_json(args.output, report)
        summary = dict(report["summary"])
        summary.pop("records", None)
        print(json.dumps(summary, indent=2))
        return 0
    if args.command == "_worker":
        return worker(args.job)
    if args.command == "cancel":
        (args.job / "cancel").touch()
        print("Cancellation requested. The current bounded request can finish first.")
        return 0
    report = json.loads((args.job / "report.json").read_text())
    if args.command == "status":
        print(json.dumps({key: report.get(key) for key in ("run_id", "status", "stage", "reason", "configuration_changed")}, indent=2))
    else:
        if args.full:
            print(json.dumps(report, indent=2))
        else:
            print(json.dumps({
                "run_id": report.get("run_id"), "status": report.get("status"),
                "reason": report.get("reason"), "requests": len(report.get("requests", [])),
                "findings": report.get("findings", []),
                "openwebui_scope": report.get("openwebui_scope"),
                "configuration_changed": False,
                "evidence_file": str(args.job / "report.json"),
            }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
