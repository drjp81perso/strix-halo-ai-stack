#!/usr/bin/env python3
"""Tests for terminal escape-sequence decoding."""
from pathlib import Path
import importlib.util
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("terminal_input", ROOT / "scripts/terminal_input.py")
keys = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = keys
SPEC.loader.exec_module(keys)


class KeyTests(unittest.TestCase):
    def decode(self, value: bytes):
        items = iter(value[1:])
        return keys.decode(value[:1], lambda: bytes([next(items)]) if value[1:] else b"")

    def test_csi_arrows(self):
        self.assertEqual("UP", self.decode(b"\x1b[A"))
        self.assertEqual("DOWN", self.decode(b"\x1b[B"))
        self.assertEqual("RIGHT", self.decode(b"\x1b[C"))
        self.assertEqual("LEFT", self.decode(b"\x1b[D"))

    def test_ss3_arrows(self):
        self.assertEqual("UP", self.decode(b"\x1bOA"))
        self.assertEqual("LEFT", self.decode(b"\x1bOD"))

    def test_standalone_escape(self):
        self.assertEqual("ESC", keys.decode(b"\x1b", lambda: b""))

    def test_regular_and_enter(self):
        self.assertEqual("q", keys.decode(b"q", lambda: b""))
        self.assertEqual("ENTER", keys.decode(b"\r", lambda: b""))


if __name__ == "__main__":
    unittest.main()
