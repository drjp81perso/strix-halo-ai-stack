#!/usr/bin/env python3
"""Tests for source configuration diagnostics."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("render_config", ROOT / "scripts/render-config.py")
renderer = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = renderer
SPEC.loader.exec_module(renderer)


class RenderConfigTests(unittest.TestCase):
    def test_reports_file_line_and_column_for_bad_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "llama-swap.yaml"
            path.write_text("models:\n  test:\n    cmd: >-\n      llama-server\n--ubatch-size 1024\n    ttl: 900\n")
            with self.assertRaises(ValueError) as context:
                renderer.load_yaml_source(path)
        message = str(context.exception)
        self.assertIn(str(path), message)
        self.assertTrue(":5:1" in message or ":6:8" in message)
        self.assertIn("expected ':'", message)

    def test_accepts_indented_runtime_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "llama-swap.yaml"
            path.write_text("models:\n  test:\n    cmd: >-\n      llama-server\n      --ubatch-size 1024\n    ttl: 900\n")
            data = renderer.load_yaml_source(path)
        self.assertIn("--ubatch-size 1024", data["models"]["test"]["cmd"])


if __name__ == "__main__":
    unittest.main()
