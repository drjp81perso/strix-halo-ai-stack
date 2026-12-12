#!/usr/bin/env python3
"""Endpoint-free tests for local model tuning policy."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("model_tuner", ROOT / "scripts/model-tuner.py")
tuner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = tuner
SPEC.loader.exec_module(tuner)


class TunerTests(unittest.TestCase):
    def test_replace_and_append_flags(self):
        command = "llama-server --batch-size 2048 --jinja"
        tuned = tuner.apply_parameters(command, {"batch_size": 4096, "ubatch_size": 1024})
        self.assertIn("--batch-size 4096", tuned)
        self.assertIn("--ubatch-size 1024", tuned)
        self.assertEqual(1, tuned.count("--batch-size"))

    def test_failure_signals_do_not_treat_invalid_artifact_as_tunable(self):
        self.assertEqual("invalid-artifact", tuner.failure_signal("tensor 'x' not found"))
        self.assertEqual("device-memory", tuner.failure_signal("VK_ERROR_OUT_OF_DEVICE_MEMORY"))
        self.assertIsNone(tuner.failure_signal("prompt eval time = 1 ms"))

    def test_parse_timing(self):
        text = """
        selected slot by LRU, n_tokens = 1000
        prompt eval time = 2000.00 ms / 1000 tokens (2.00 ms per token, 500.00 tokens per second)
        eval time = 1000.00 ms / 25 tokens (40.00 ms per token, 25.00 tokens per second)
        """
        value = tuner.parse_timing(text)
        self.assertEqual(500.0, value["prompt_tps"])
        self.assertEqual(25.0, value["generation_tps"])
        self.assertEqual(1000, value["slot_tokens"])

    def test_candidate_space_is_staged_not_cartesian(self):
        values = tuner.candidate_space()
        self.assertLessEqual(len(values), 10)
        self.assertEqual(2048, values[0]["batch_size"])
        self.assertEqual(8192, values[-1]["batch_size"])
        self.assertEqual(16384, values[-1]["cache_ram_mib"])

    def test_search_selects_highest_passing_score(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "registry").mkdir()
            registry = root / "registry/models.yaml"
            registry.write_text(yaml.safe_dump({"models": [{"id": "llm/test", "enabled": True}]}))
            old_root, old_registry, old_state = tuner.ROOT, tuner.REGISTRY, tuner.STATE_ROOT
            tuner.ROOT, tuner.REGISTRY, tuner.STATE_ROOT = root, registry, root / "state/tuning"
            try:
                def runner(_, parameters):
                    value = parameters["batch_size"]
                    return {"functional_passed": True, "prompt_tps": value / 4, "generation_tps": 20, "reuse_ratio": .9, "memory_reserve_gib": 4, "logs": ""}
                report = tuner.search("llm/test", "hw", runner, [
                    {"batch_size": 2048, "ubatch_size": 512},
                    {"batch_size": 4096, "ubatch_size": 1024},
                ])
            finally:
                tuner.ROOT, tuner.REGISTRY, tuner.STATE_ROOT = old_root, old_registry, old_state
        self.assertEqual(4096, report["parameters"]["batch_size"])
        self.assertEqual("pass", report["status"])

    def test_apply_restores_registry_on_validation_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "registry").mkdir()
            registry = root / "registry/models.yaml"
            original_command = "llama-server --batch-size 2048 --jinja"
            registry.write_text(yaml.safe_dump({"models": [{"id": "llm/test", "enabled": True, "runtime_definition": {"cmd": original_command}}]}))
            old_root, old_registry = tuner.ROOT, tuner.REGISTRY
            old_validate, old_run = tuner.validate_model, tuner.run_command
            tuner.ROOT, tuner.REGISTRY = root, registry
            tuner.validate_model = lambda _: (_ for _ in ()).throw(RuntimeError("fail"))
            tuner.run_command = lambda *args, **kwargs: type("R", (), {"returncode": 0})()
            try:
                with self.assertRaises(RuntimeError):
                    tuner.apply_best("llm/test", {"status": "pass", "parameters": {"batch_size": 4096}})
                restored = yaml.safe_load(registry.read_text())["models"][0]["runtime_definition"]["cmd"]
            finally:
                tuner.ROOT, tuner.REGISTRY = old_root, old_registry
                tuner.validate_model, tuner.run_command = old_validate, old_run
        self.assertEqual(original_command, restored)


if __name__ == "__main__":
    unittest.main()
