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
    if result["webui_chat_path"] not in ("/api/chat/completions", "/api/v1/chat/completions"):
        raise ValueError("CACHE_DIAG_WEBUI_CHAT_PATH is not a supported chat API path")
    try:
        result["prompt_words"] = int(result["prompt_words"])
        result["request_timeout"] = float(result["request_timeout"])
        result["max_seconds"] = float(result["max_seconds"])
    except (ValueError, TypeError):
        raise ValueError("Diagnostic prompt size and timeouts must be numeric") from None
    if not 128 <= result["prompt_words"] <= 16384:
        raise ValueError("Diagnostic prompt-words must be between 128 and 16384")
    if not 1 <= result["request_timeout"] <= 300 or not 10 <= result["max_seconds"] <= 3600:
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
    if endpoint_addresses(config["direct_base"]) & endpoint_addresses(config["working_base"]):
        raise ValueError("The diagnostic endpoint must not be the working gateway")
    if not config.get("confirmed_isolation"):
        raise ValueError("Confirm that the test service has separate residency and concurrent memory headroom")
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

    def call(self, path: str, body=None, request_id="") -> dict:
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
                raw = response.read(2 * 1024 * 1024 + 1)
                status = response.status
        except urllib.error.HTTPError as error:
            status = error.code
            raw = b""  # Do not save error bodies that may contain prompts or credentials.
        elapsed = time.monotonic() - started
        if len(raw) > 2 * 1024 * 1024:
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


def snapshot(client: Client) -> dict:
    """Read test-service properties and slots. Never call model-control endpoints."""
    props = client.call("/props")
    slots = client.call("/slots")
    data = props["data"] if isinstance(props["data"], dict) else {}
    rows = slots["data"] if isinstance(slots["data"], list) else []
    return {
        "props_status": props["status"], "slots_status": slots["status"],
        "model_path_hash": digest(data.get("model_path", "")),
        "build_info": data.get("build_info"), "total_slots": data.get("total_slots"),
        "is_sleeping": data.get("is_sleeping"),
        "slots": [
            {key: row.get(key) for key in ("id", "id_task", "is_processing", "n_ctx", "n_tokens")}
            for row in rows if isinstance(row, dict)
        ],
    }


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
        if ratio is None or after is None:
            results.append({"stage": stage, "finding": "inconclusive", "reason": "Cache counters are unavailable or the request sequence did not complete"})
        elif ratio >= .8 and after < ratio - .3:
            results.append({"stage": stage, "finding": "cache-displacement-observed", "reason": "An unrelated synthetic request reduced reuse relative to the stable-prefix control"})
        elif ratio < .5:
            results.append({"stage": stage, "finding": "low-stable-prefix-reuse", "reason": "The uninterrupted follow-up re-evaluated most of its prefix"})
        else:
            results.append({"stage": stage, "finding": "reuse-retained", "reason": "The stable-prefix control and interference test retained useful cache"})
    direct = next((r for r in results if r["stage"] == "direct"), {})
    webui = next((r for r in results if r["stage"] == "openwebui"), {})
    if direct.get("finding") == "reuse-retained" and webui.get("finding") == "low-stable-prefix-reuse":
        results.append({"stage": "comparison", "finding": "openwebui-path-difference", "reason": "Direct reuse passed; the Open WebUI path did not. Inspect prompt filters and task routing"})
    return results


def test_sequence(client: Client, direct: Client, config: dict, stage: str, job: Path, report: dict, deadline: float) -> bool:
    """Use identical synthetic request bodies across the two API paths."""
    marker = report["run_id"] + "-" + stage
    prefix = ("alpha beta gamma delta epsilon zeta eta theta\n" * (config["prompt_words"] // 8))
    messages = [
        {"role": "system", "content": "Diagnostic " + marker + ". Reply briefly without tools."},
        {"role": "user", "content": prefix + "\nConfirm readiness in one sentence."},
    ]
    base = {"model": config["test_model"], "temperature": 0, "max_tokens": 128, "stream": False}
    path = "/v1/chat/completions" if stage == "direct" else config["webui_chat_path"]
    def send(label, value):
        check_cancel(job, deadline)
        body = dict(base, messages=value)
        if stage == "openwebui":
            # Do not enable tools, web search, or automatic tasks in the baseline.
            body["background_tasks"] = {"title_generation": False, "tags_generation": False, "follow_up_generation": False}
        rid = report["run_id"] + "-" + stage + "-" + label
        before = snapshot(direct)
        check_cancel(job, deadline)
        client.timeout = min(config["request_timeout"], max(1, deadline - time.monotonic()))
        result = client.call(path, body, rid)
        summary = response_summary(result, body, label, rid)
        summary.update(stage=stage, before=before, after=snapshot(direct))
        report["requests"].append(summary)
        atomic_json(job / "report.json", report)
        if before["model_path_hash"] != summary["after"]["model_path_hash"]:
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
    send("changed-prefix", changed)
    return True


def check_cancel(job: Path, deadline: float) -> None:
    if (job / "cancel").exists():
        raise InterruptedError("Diagnostic cancelled")
    if time.monotonic() >= deadline:
        raise TimeoutError("Diagnostic runtime limit reached")


def execute(config: dict, job: Path, tokens: dict) -> dict:
    report = {"schema": 1, "run_id": job.name, "status": "running", "stage": "preflight", "requests": [], "findings": [], "configuration_changed": False, "limitations": ["A separate model does not prove the working model behaves identically", "Process restart cannot be excluded without a process-identity trace", "Companion-task scheduling requires a trace from the installed Open WebUI version"]}
    atomic_json(job / "report.json", report)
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
        if ids != [config["test_model"]]:
            raise ValueError("Use a dedicated test service that exposes only the exact test model ID")
        report["test_service"] = snapshot(direct)
        if report["test_service"].get("total_slots") is None:
            raise ValueError("The isolated service must expose /props so slot capacity can be checked")
        if any(row.get("is_processing") for row in report["test_service"]["slots"]):
            raise ValueError("The isolated model is busy. Wait for it to become idle")
        report["stage"] = "direct"
        atomic_json(job / "report.json", report)
        test_sequence(direct, direct, config, "direct", job, report, deadline)
        if config.get("webui_base"):
            check_cancel(job, deadline)
            report["stage"] = "openwebui"
            report["openwebui_scope"] = "API serialization/filter path only; browser-created task scheduling was not verified"
            atomic_json(job / "report.json", report)
            webui = Client(config["webui_base"], tokens.get("webui", ""), config["request_timeout"])
            test_sequence(webui, direct, config, "openwebui", job, report, deadline)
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
        report["findings"] = findings(report["requests"])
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
        overrides.update(confirmed_isolation=args.confirm_isolated_service,
                         confirmed_webui_isolation=args.confirm_isolated_webui_routing)
        try:
            config = settings(overrides)
            job = start(config)
        except ValueError as error:
            parser.error(str(error))
        print("DIAGNOSTIC_STARTED", job)
        print("No service or model configuration was changed.")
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
