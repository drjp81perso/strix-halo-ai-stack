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
def service(forward=None, counters=True, extra_model=False, fail_post=False, working_resident=False):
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
            if self.path == "/running":
                self.send({"running": [{"model": "work/model", "state": "ready"}] if working_resident else [{"model": "test/model", "state": "ready", "ttl": 3600}]})
            elif self.path == "/health":
                self.send({"status": "ok"})
            elif self.path in ("/v1/models", "/api/models"):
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
            if self.path.endswith(("/apply-template", "/tokenize")):
                self.send({}, 404)
                return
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
        "webui_base": webui or "", "isolation": "endpoint", "webui_chat_path": "/api/chat/completions",
        "prompt_words": 128, "request_timeout": 3, "max_seconds": 20,
    }


class CacheDiagnosticTests(unittest.TestCase):
    def test_environment_precedence_and_secret_preservation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            original = 'CACHE_DIAG_TEST_MODEL=file/model\nCACHE_DIAG_TOKEN="file-secret"\nOPENWEBUI_TOKEN="webui-secret"\nCACHE_DIAG_PROMPT_WORDS=1024\n'
            path.write_text(original)
            values = diag.environment({"CACHE_DIAG_TEST_MODEL": "process/model", "CACHE_DIAG_TOKEN": ""}, path)
            self.assertEqual("process/model", values["CACHE_DIAG_TEST_MODEL"])
            self.assertEqual("file-secret", values["CACHE_DIAG_TOKEN"])
            self.assertEqual("webui-secret", values["OPENWEBUI_TOKEN"])
            result = diag.settings({"test_model": "job/model", "working_model": "work/model", "direct_base": "http://127.0.0.1:9999"}, values)
            self.assertEqual("job/model", result["test_model"])
            self.assertEqual(1024, result["prompt_words"])
            self.assertNotIn("file-secret", json.dumps(result))
            self.assertNotIn("webui-secret", json.dumps(result))
            self.assertEqual(original, path.read_text())

    def test_cli_uses_defaults_but_keeps_confirmation_explicit(self):
        values = {"CACHE_DIAG_TEST_MODEL": "test/model", "CACHE_DIAG_WORKING_MODEL": "work/model", "CACHE_DIAG_BASE": "http://127.0.0.1:9999"}
        captured = []
        with patch.object(diag, "environment", return_value=values), patch.object(diag, "start", side_effect=lambda config: captured.append(config) or Path("/tmp/mock-job")):
            self.assertEqual(0, diag.main(["start", "--test-model", "explicit/model", "--confirm-isolated-service"]))
        self.assertEqual("explicit/model", captured[0]["test_model"])
        self.assertEqual("work/model", captured[0]["working_model"])
        self.assertTrue(captured[0]["confirmed_isolation"])

    def test_shell_dispatch_does_not_overwrite_process_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            wrapper = root / "scripts/ai-stack"
            wrapper.write_text((ROOT / "scripts/ai-stack").read_text())
            (root / ".env").write_text("CACHE_DIAG_TEST_MODEL=file/model\n")
            (root / "scripts/cache-diagnostic.py").write_text("import os; print(os.environ['CACHE_DIAG_TEST_MODEL'])")
            env = dict(os.environ, CACHE_DIAG_TEST_MODEL="process/model")
            result = subprocess.run(["bash", str(wrapper), "cache-diagnostic", "status"], env=env, text=True, capture_output=True)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual("process/model", result.stdout.strip())

    def test_cli_defaults_and_explicit_empty_webui(self):
        values = {"CACHE_DIAG_TEST_MODEL": "test/model", "CACHE_DIAG_WORKING_MODEL": "work/model", "CACHE_DIAG_BASE": "http://127.0.0.1:9999", "CACHE_DIAG_WEBUI_BASE": "http://127.0.0.1:8080", "CACHE_DIAG_WEBUI_CHAT_PATH": "/api/v1/chat/completions", "CACHE_DIAG_REQUEST_TIMEOUT_SECONDS": "120", "CACHE_DIAG_MAX_SECONDS": "1800"}
        defaults = diag.settings(values=values)
        self.assertEqual(120, defaults["request_timeout"])
        self.assertEqual(1800, defaults["max_seconds"])
        self.assertEqual("/api/v1/chat/completions", defaults["webui_chat_path"])
        self.assertFalse(defaults["confirmed_isolation"])
        result = diag.settings({"webui_base": "", "request_timeout": 90}, values)
        self.assertIsNone(result["webui_base"])
        self.assertEqual(90, result["request_timeout"])

    def test_bad_environment_limits_fail_before_start(self):
        with self.assertRaises(ValueError):
            diag.settings(values={"CACHE_DIAG_PROMPT_WORDS": "500000"}, require_endpoints=False)
        with self.assertRaises(ValueError):
            diag.settings(values={"CACHE_DIAG_REQUEST_TIMEOUT_SECONDS": "nan"}, require_endpoints=False)
        with self.assertRaises(ValueError):
            diag.settings(values={"CACHE_DIAG_WEBUI_CHAT_PATH": "/wrong"}, require_endpoints=False)

    def test_provider_ids_map_only_to_unique_catalog_match(self):
        self.assertEqual("test/model", diag.verified_model_id("provider.test/model", ["test/model", "work/model"]))
        self.assertEqual("provider.test/model", diag.verified_model_id("test/model", ["provider.test/model"]))
        with self.assertRaises(ValueError):
            diag.verified_model_id("test/model", ["provider.test/model", "other.test/model"])

    def test_model_isolation_accepts_shared_url_without_unloading(self):
        with service(extra_model=True) as (base, events), tempfile.TemporaryDirectory() as directory:
            value = dict(config(base), working_base=base, isolation="model")
            result = diag.execute(value, Path(directory), {})
            self.assertEqual("complete", result["status"], result)
            self.assertEqual("test/model", result["model_mapping"]["backend_test_model"])
            posts = [row for row in events if row[0] == "POST" and row[1] in ("/v1/chat/completions", "/api/chat/completions")]
            self.assertTrue(posts)
            self.assertTrue(all(row[2]["model"] == "test/model" for row in posts))
            self.assertFalse(any("unload" in row[1] for row in events))

    def test_shared_gateway_refuses_resident_working_model(self):
        with service(extra_model=True, working_resident=True) as (base, events), tempfile.TemporaryDirectory() as directory:
            value = dict(config(base), working_base=base, isolation="model")
            result = diag.execute(value, Path(directory), {})
            self.assertEqual("inconclusive", result["status"])
            self.assertIn("Protected working model", result["reason"])
            self.assertFalse(any(row[0] == "POST" for row in events))

    def test_residency_loss_takes_priority_over_cache_displacement(self):
        rows = [
            {"stage": "direct", "label": "follow-up", "http_status": 200, "has_final_text": True, "reuse_ratio": .99},
            {"stage": "direct", "label": "unrelated", "http_status": 200, "has_final_text": True, "reuse_ratio": 0, "before": {"test_model_resident": True}, "after": {"test_model_resident": False}},
            {"stage": "direct", "label": "after-unrelated", "http_status": 200, "has_final_text": True, "reuse_ratio": 0},
        ]
        self.assertEqual("model-residency-loss-observed", diag.findings(rows)[0]["finding"])

    def test_history_summary_ignores_unavailable_cache_counters(self):
        rows = [
            {"id": 1, "model": "work/model", "timestamp": "2026-12-12T19:00:00Z", "resp_status_code": 200, "tokens": {"input_tokens": 200000, "cache_tokens": 199000}},
            {"id": 2, "model": "work/model", "timestamp": "2026-12-12T19:00:02Z", "resp_status_code": 200, "tokens": {"input_tokens": 200000, "cache_tokens": -1}},
        ]
        result = diag.summarize_history(rows)
        self.assertEqual(1, result["usable_records"])
        self.assertEqual(1, result["long_records_above_90_percent_reuse"])

    def test_log_observation_does_not_copy_arbitrary_text(self):
        self.assertEqual({}, diag.log_event("SECRET_TOKEN some unrelated user content"))
        event = diag.log_event("slot select: id 0 | task -1 | selected slot by LRU, n_tokens = 1227 SECRET_TOKEN")
        self.assertEqual(1227, event["n_tokens"])
        self.assertNotIn("SECRET_TOKEN", json.dumps(event))

    def test_env_template_covers_all_loader_keys(self):
        text = (ROOT / ".env.example").read_text()
        for key, _ in diag.SETTING_KEYS.values():
            self.assertIn(key + "=", text)
        for key in diag.TOKEN_NAMES.values():
            self.assertIn(key + "=", text)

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
            self.assertEqual(6, len(webui_events))
            requests = [row for row in direct_events if row[0] == "POST" and row[1] == "/v1/chat/completions"]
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
