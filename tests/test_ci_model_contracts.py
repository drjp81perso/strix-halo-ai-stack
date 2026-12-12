#!/usr/bin/env python3
"""Tests for endpoint-free model contract validation."""
from pathlib import Path
import importlib.util
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ci_model_contracts", ROOT / "scripts/ci-model-contracts.py")
contracts = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = contracts
SPEC.loader.exec_module(contracts)


class ContractTests(unittest.TestCase):
    def test_repository_contracts_pass(self):
        self.assertEqual(0, contracts.main())

    def test_all_enabled_models_have_explicit_runtime_paths(self):
        registry = contracts.load("registry/models.yaml", {"models": []})
        for model in registry["models"]:
            if not model.get("enabled") or not model.get("engine", "").startswith("llama.cpp"):
                continue
            command = model["runtime_definition"]["cmd"]
            self.assertNotIn("*.gguf", command, model["id"])
            self.assertIn("--model /models/", command, model["id"])


if __name__ == "__main__":
    unittest.main()
