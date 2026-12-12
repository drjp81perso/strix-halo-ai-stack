"""Endpoint-free integration tests for asynchronous cache diagnostics."""
import contextlib
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cache_diagnostic", ROOT / "scripts/cache-diagnostic.py")
diag = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diag)


@contextlib.contextmanager
def service(forward=None, counters=True, extra_model=False, fail_post=False):
    events = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, value, status=200):
            raw = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            events.append(("GET", self.path, None))
            if self.path == "/health":
                self.send({"status": "ok"})
            elif self.path == "/v1/models":
                models = [{"id": "test/model"}]
                if extra_model:
                    models.append({"id": "work/model"})
                self.send({"data": models})
            elif self.path == "/props":
                self.send({"total_slots": 1, "model_path": "isolated/model.gguf", "build_info": "fixture"})
            elif self.path == "/slots":
                self.send([{"id": 0, "n_ctx": 32768, "is_processing": False}])
            else:
                self.send({}, 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.append(("POST", self.path, body))
            if fail_post:
                self.send({"error": "secret-and-full-prompt"}, 500)
                return
            if forward:
                req = urllib.request.Request(forward + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Cache-Diagnostic-ID": self.headers.get("X-Cache-Diagnostic-ID", "")})
                with urllib.request.urlopen(req) as response:
                    self.send(json.load(response))
                return
            rid = self.headers.get("X-Cache-Diagnostic-ID", "")
            cached = 4000 if rid.endswith("-follow-up") else 0
            response = {
                "model": body["model"],
                "choices": [{"finish_reason": "stop", "message": {"content": "Ready."}}],
            }
            if counters:
                response["timings"] = {"cache_n": cached, "prompt_n": 4096 - cached}
                response["usage"] = {"prompt_tokens": 4096}
            self.send(response)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port), events
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def config(base, webui=None):
    return {
        "test_model": "test/model", "working_model": "work/model",
        "direct_base": base, "working_base": "http://127.0.0.1:9292",
        "confirmed_isolation": True, "confirmed_webui_isolation": bool(webui),
        "webui_base": webui, "webui_chat_path": "/api/chat/completions",
        "prompt_words": 128, "request_timeout": 3, "max_seconds": 20,
    }


class CacheDiagnosticTests(unittest.TestCase):
    def test_working_endpoint_and_model_are_rejected_before_network_io(self):
        value = config("http://localhost:9292")
        with self.assertRaises(ValueError):
            diag.isolation_check(value)
        value = config("http://127.0.0.1:9999")
        value["test_model"] = value["working_model"]
        with self.assertRaises(ValueError):
            diag.isolation_check(value)

    def test_openwebui_routing_must_be_confirmed(self):
        value = config("http://127.0.0.1:9999", "http://127.0.0.1:8080")
        value["confirmed_webui_isolation"] = False
        with self.assertRaises(ValueError):
            diag.isolation_check(value)

    def test_complete_direct_then_openwebui_sequence(self):
        with service() as (base, direct_events), service(forward=base) as (webui, webui_events), tempfile.TemporaryDirectory() as directory:
            job = Path(directory) / "job"
            job.mkdir()
            result = diag.execute(config(base, webui), job, {"direct": "private-token", "webui": "private-webui-token"})
            self.assertEqual("complete", result["status"])
            self.assertEqual(10, len(result["requests"]))
            self.assertEqual(["direct"] * 5 + ["openwebui"] * 5, [row["stage"] for row in result["requests"]])
            self.assertEqual("cache-displacement-observed", result["findings"][0]["finding"])
            self.assertEqual(5, len(webui_events))
            requests = [row for row in direct_events if row[0] == "POST"]
            self.assertEqual(10, len(requests))
            self.assertTrue(all(row[1] == "/v1/chat/completions" for row in requests))
            self.assertTrue(all(row[2]["model"] == "test/model" for row in requests))
            report = (job / "report.json").read_text()
            self.assertNotIn("private-token", report)
            self.assertNotIn("private-webui-token", report)
            self.assertNotIn("alpha beta gamma", report)
            self.assertFalse(result["configuration_changed"])

    def test_missing_cache_counters_are_inconclusive_not_zero_reuse(self):
        with service(counters=False) as (base, _), tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            result = diag.execute(config(base), job, {})
            self.assertEqual("inconclusive", result["findings"][0]["finding"])
            self.assertIsNone(result["requests"][1]["reuse_ratio"])

    def test_shared_catalog_is_rejected_without_inference(self):
        with service(extra_model=True) as (base, events), tempfile.TemporaryDirectory() as directory:
            result = diag.execute(config(base), Path(directory), {})
            self.assertEqual("inconclusive", result["status"])
            self.assertFalse(any(row[0] == "POST" for row in events))

    def test_error_response_body_is_not_saved(self):
        with service(fail_post=True) as (base, _), tempfile.TemporaryDirectory() as directory:
            result = diag.execute(config(base), Path(directory), {})
            self.assertEqual("inconclusive", result["status"])
            self.assertNotIn("secret-and-full-prompt", json.dumps(result))
            self.assertEqual(500, result["requests"][0]["http_status"])

    def test_cancel_prevents_inference(self):
        with service() as (base, events), tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            (job / "cancel").touch()
            result = diag.execute(config(base), job, {})
            self.assertEqual("cancelled", result["status"])
            self.assertFalse(any(row[0] == "POST" for row in events))

    def test_real_detached_worker_completes_without_credentials_in_job(self):
        with service() as (base, _), tempfile.TemporaryDirectory() as directory:
            with patch.object(diag, "OUTPUT", Path(directory)), patch.dict(os.environ, {"CACHE_DIAG_TOKEN": "worker-secret"}):
                started = time.monotonic()
                job = diag.start(config(base))
                self.assertLess(time.monotonic() - started, 2)
                self.assertNotIn("worker-secret", (job / "job.json").read_text())
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    report = json.loads((job / "report.json").read_text())
                    if report["status"] not in ("queued", "running"):
                        break
                    time.sleep(.05)
                self.assertEqual("complete", report["status"], report)
                diag.CHILDREN[-1].wait(timeout=5)

    def test_cache_counters_from_usage_details(self):
        result = diag.safe_counts({"usage": {"prompt_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 900}}})
        self.assertEqual(.9, result["reuse_ratio"])
        self.assertEqual(100, result["evaluated_tokens"])

    def test_rejects_credentials_in_endpoint(self):
        with self.assertRaises(ValueError):
            diag.normalize_base("http://user:secret@localhost:9999")


if __name__ == "__main__":
    unittest.main()
