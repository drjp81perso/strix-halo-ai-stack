#!/usr/bin/env python3
"""Tests for model catalog formatting and verification."""
from pathlib import Path
import importlib.util
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("list_models", ROOT / "scripts/list-models.py")
models = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = models
SPEC.loader.exec_module(models)


class ListModelsTests(unittest.TestCase):
    def catalog(self):
        return {
            "data": [
                {
                    "id": "llm/example",
                    "status": {"value": "unloaded"},
                    "context_length": 16384,
                    "description": "Example model",
                    "meta": {"llamaswap": {"type": "model"}},
                },
                {
                    "id": "group/example",
                    "meta": {"llamaswap": {"type": "group"}},
                },
            ]
        }

    def test_formats_header_without_undefined_names(self):
        output = models.format_catalog(self.catalog())
        self.assertIn("ID", output)
        self.assertIn("STATE", output)
        self.assertIn("llm/example", output)
        self.assertNotIn("group/example", output)

    def test_rows_support_exposure_verification(self):
        ids = {item["id"] for item in models.rows(self.catalog())}
        self.assertIn("llm/example", ids)
        self.assertNotIn("llm/missing", ids)


if __name__ == "__main__":
    unittest.main()
