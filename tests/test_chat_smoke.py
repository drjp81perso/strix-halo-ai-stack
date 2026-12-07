#!/usr/bin/env python3
"""Tests for the generic candidate chat smoke contract."""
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


class ChatSmokeTests(unittest.TestCase):
    def test_accepts_nonempty_stop_response(self):
        runner.validate("chat-smoke", {
            "choices": [{"finish_reason": "stop", "message": {"content": "Ready."}}]
        }, {})

    def test_accepts_nonempty_length_response(self):
        runner.validate("chat-smoke", {
            "choices": [{"finish_reason": "length", "message": {"content": "The model produced text"}}]
        }, {})

    def test_accepts_reasoning_text_when_content_is_empty(self):
        runner.validate("chat-smoke", {
            "choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": "Ready"}}]
        }, {})

    def test_rejects_empty_response(self):
        with self.assertRaises(RuntimeError):
            runner.validate("chat-smoke", {
                "choices": [{"finish_reason": "stop", "message": {"content": ""}}]
            }, {})


if __name__ == "__main__":
    unittest.main()
