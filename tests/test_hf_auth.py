#!/usr/bin/env python3
"""Tests for Hugging Face token loading and propagation."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("hf_auth", ROOT / "scripts/hf_auth.py")
auth = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = auth
SPEC.loader.exec_module(auth)


class AuthTests(unittest.TestCase):
    def test_exported_process_token_has_priority(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("HF_TOKEN=file-token\n")
            value, source = auth.token({"HF_TOKEN": "process-token"}, path)
        self.assertEqual("process-token", value)
        self.assertEqual("process:HF_TOKEN", source)

    def test_empty_process_value_does_not_hide_file_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("HF_TOKEN=file-token\n")
            value, source = auth.token({"HF_TOKEN": ""}, path)
        self.assertEqual("file-token", value)
        self.assertEqual("file:HF_TOKEN", source)

    def test_environment_sets_both_supported_names(self):
        env, source = auth.environment({"HF_TOKEN": "token"})
        self.assertEqual("token", env["HF_TOKEN"])
        self.assertEqual("token", env["HUGGING_FACE_HUB_TOKEN"])
        self.assertEqual("process:HF_TOKEN", source)

    def test_status_does_not_expose_token(self):
        self.assertEqual("authenticated", auth.masked_status("process:HF_TOKEN"))
        self.assertEqual("anonymous", auth.masked_status("none"))

    def test_diagnostic_reports_source_without_token(self):
        result = auth.diagnostic({"HF_TOKEN": "super-secret-token"})
        self.assertEqual("authenticated", result["HF_AUTH"])
        self.assertEqual("process:HF_TOKEN", result["HF_TOKEN_SOURCE"])
        self.assertEqual("yes", result["HF_TOKEN_EXPORTED"])
        self.assertEqual("yes", result["HF_CLIENT_RECEIVED"])
        self.assertNotIn("super-secret-token", str(result))

    def test_file_token_is_received_but_not_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("HF_TOKEN=file-secret\n")
            result = auth.diagnostic({}, path)
        self.assertEqual("file:HF_TOKEN", result["HF_TOKEN_SOURCE"])
        self.assertEqual("no", result["HF_TOKEN_EXPORTED"])
        self.assertEqual("yes", result["HF_CLIENT_RECEIVED"])


if __name__ == "__main__":
    unittest.main()
