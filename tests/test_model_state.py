#!/usr/bin/env python3
"""Tests for lifecycle state and adjacent transition rules."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("model_state", ROOT / "scripts/model_state.py")
state = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = state
SPEC.loader.exec_module(state)


def evidence(**values):
    defaults = dict(
        registered=True, resolvable=True, resolved=False, installed=False, qualified=False,
        enabled=False, exposed=False, has_runtime=False, has_test=False,
        promotion_stage="", error="",
    )
    defaults.update(values)
    return state.Evidence(**defaults)


class StateTests(unittest.TestCase):
    def test_forward_flow(self):
        cases = [
            (evidence(), "candidate", ["Resolve"]),
            (evidence(resolved=True), "resolved", ["Install", "Return to candidate"]),
            (evidence(resolved=True, installed=True, has_runtime=True, has_test=True), "installed", ["Test"]),
            (evidence(resolved=True, installed=True, qualified=True, has_runtime=True, has_test=True), "qualified", ["Promote", "Test again"]),
            (evidence(resolved=True, installed=True, qualified=True, enabled=True, exposed=True, has_runtime=True, has_test=True, promotion_stage="exposed"), "active", ["Use", "Tune", "Diagnose context reuse", "Demote"]),
        ]
        for value, expected_state, actions in cases:
            with self.subTest(expected_state):
                actual = state.calculate(value)
                self.assertEqual(expected_state, actual)
                self.assertEqual(actions, [item.name for item in state.transitions(actual, value)])

    def test_unsupported_acquisition_is_error(self):
        value = evidence(resolvable=False)
        self.assertEqual("error", state.calculate(value))
        self.assertEqual(
            ["Repair", "Reset to candidate"],
            [item.name for item in state.transitions("error", value)],
        )

    def test_active_partial_promotion_offers_finish_first(self):
        value = evidence(
            resolved=True, installed=True, qualified=True, enabled=True, exposed=True,
            has_runtime=True, has_test=True, promotion_stage="restarted",
        )
        self.assertEqual("active", state.calculate(value))
        self.assertEqual(
            ["Finish promotion", "Use", "Tune", "Diagnose context reuse", "Demote"],
            [item.name for item in state.transitions("active", value)],
        )

    def test_exposed_promotion_does_not_offer_finish(self):
        value = evidence(
            resolved=True, installed=True, qualified=True, enabled=True, exposed=True,
            has_runtime=True, has_test=True, promotion_stage="exposed",
        )
        self.assertEqual(["Use", "Tune", "Diagnose context reuse", "Demote"], [item.name for item in state.transitions("active", value)])

    def test_failed_qualification_record_is_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("registry", "state", "tests", "config"):
                (root / name).mkdir()
            model = {"id": "llm/test", "enabled": False, "runtime_definition": {"cmd": "x"}, "acquisition": {"format": "gguf"}}
            (root / "registry/models.lock.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"primary_file": "x.gguf", "files": [{"path": "x.gguf"}]}}}))
            (root / "state/models-installed.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"status": "verified"}}}))
            (root / "state/model-qualifications.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"passed": False, "failure": "invalid-artifact"}}}))
            (root / "tests/models.yaml").write_text(yaml.safe_dump({"tests": {"llm/test": {"kind": "chat-smoke"}}}))
            value = state.evidence_for(root, model)
            self.assertEqual("error", state.calculate(value))
            self.assertEqual("invalid-artifact", value.error)
            self.assertEqual(["Repair", "Reset to candidate"], [item.name for item in state.transitions("error", value)])

    def test_qualified_without_runtime_or_test_is_error(self):
        value = evidence(resolved=True, installed=True, qualified=True)
        self.assertEqual("error", state.calculate(value))
        self.assertEqual(
            ["Repair", "Reset to candidate"],
            [item.name for item in state.transitions("error", value)],
        )

    def test_install_requires_resolution(self):
        value = evidence(installed=True)
        self.assertEqual("error", state.calculate(value))
        self.assertEqual(
            ["Repair", "Reset to candidate"],
            [item.name for item in state.transitions("error", value)],
        )

    def test_test_requires_runtime_and_test_definition(self):
        value = evidence(resolved=True, installed=True)
        self.assertEqual("installed", state.calculate(value))
        self.assertEqual((), state.transitions("installed", value))

    def test_active_requires_all_previous_evidence(self):
        value = evidence(enabled=True, exposed=True, has_runtime=True, has_test=True)
        self.assertEqual("error", state.calculate(value))

    def test_exposed_but_disabled_is_error(self):
        value = evidence(exposed=True)
        self.assertEqual("error", state.calculate(value))

    def test_evidence_reads_authoritative_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("registry", "state", "tests", "config"):
                (root / name).mkdir()
            model = {"id": "llm/test", "enabled": False, "runtime_definition": {"cmd": "x"}}
            (root / "registry/models.lock.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"primary_file": "x.gguf", "files": [{"path": "x.gguf"}]}}}))
            (root / "state/models-installed.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"status": "verified"}}}))
            (root / "state/model-qualifications.yaml").write_text(yaml.safe_dump({"models": {"llm/test": {"passed": True}}}))
            (root / "tests/models.yaml").write_text(yaml.safe_dump({"tests": {"llm/test": {"kind": "exact-chat"}}}))
            (root / "config/llama-swap.yaml").write_text(yaml.safe_dump({"models": {}}))
            value = state.evidence_for(root, model)
            self.assertEqual("qualified", state.calculate(value))


if __name__ == "__main__":
    unittest.main()
