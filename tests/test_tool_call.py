#!/usr/bin/env python3
"""Tests for the structured tool-call qualification contract."""
from pathlib import Path
import importlib.util
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("protocol_runner", ROOT / "tests/run.py")
runner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


class ToolCallTests(unittest.TestCase):
    def response(self, arguments='{"path":"/tmp/tool-check.txt","content":"ready"}'):
        return {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [{"type": "function", "function": {"name": "write_file", "arguments": arguments}}]}}]}

    def test_accepts_complete_tool_call(self):
        runner.validate("tool-call", self.response(), {})

    def test_rejects_incomplete_json(self):
        with self.assertRaises(RuntimeError):
            runner.validate("tool-call", self.response('{"path":"/tmp/tool-check.txt"'), {})

    def test_rejects_wrong_function(self):
        value = self.response()
        value["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "other"
        with self.assertRaises(RuntimeError):
            runner.validate("tool-call", value, {})


if __name__ == "__main__":
    unittest.main()
