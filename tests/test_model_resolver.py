#!/usr/bin/env python3
"""Unit tests for GGUF artifact resolution."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("model_resolver", ROOT / "scripts" / "model_resolver.py")
resolver = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = resolver
SPEC.loader.exec_module(resolver)


class ResolverTests(unittest.TestCase):
    def test_groups_complete_shards_and_rejects_partial_family(self):
        siblings = [
            {"rfilename": "Q5_K_M/model-Q5_K_M-00001-of-00002.gguf", "size": 10},
            {"rfilename": "Q5_K_M/model-Q5_K_M-00002-of-00002.gguf", "size": 11},
            {"rfilename": "Q4_K_M/model-Q4_K_M-00001-of-00002.gguf", "size": 8},
        ]
        groups = resolver.group_gguf_files(siblings)
        self.assertEqual([1, 2], [item.shard for item in groups["Q5_K_M"]])
        self.assertNotIn("Q4_K_M", groups)

    def test_groups_unsharded_quantization(self):
        groups = resolver.group_gguf_files([
            {"rfilename": "model-Q4_K_M.gguf", "size": 12},
            {"rfilename": "mmproj-Q8_0.gguf", "size": 2},
        ])
        self.assertEqual("model-Q4_K_M.gguf", groups["Q4_K_M"][0].path)

    def test_resolve_prefers_policy_and_adds_one_projector(self):
        original = resolver.repository_metadata
        resolver.repository_metadata = lambda _: {
            "sha": "abc123",
            "siblings": [
                {"rfilename": "model-Q4_K_M.gguf", "size": 8},
                {"rfilename": "model-Q5_K_M.gguf", "size": 10},
                {"rfilename": "mmproj-BF16.gguf", "size": 3},
                {"rfilename": "mmproj-Q8_0.gguf", "size": 2},
            ],
        }
        try:
            result = resolver.resolve("owner/model", budget_bytes=12)
        finally:
            resolver.repository_metadata = original
        self.assertEqual("Q5_K_M", result.quantization)
        self.assertEqual("model-Q5_K_M.gguf", result.primary_file)
        self.assertEqual("mmproj-Q8_0.gguf", result.projector_file)
        self.assertEqual(12, result.total_bytes)

    def test_lock_round_trip(self):
        resolution = resolver.Resolution(
            repository="owner/model", revision="abc", format="gguf",
            quantization="Q4_K_M", total_bytes=10,
            primary_file="model-Q4_K_M.gguf", projector_file=None,
            files=(resolver.Artifact("model-Q4_K_M.gguf", 10),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "models.lock.yaml"
            resolver.save_resolution("llm/test", resolution, path)
            data = yaml.safe_load(path.read_text())
        self.assertEqual("abc", data["models"]["llm/test"]["revision"])
        self.assertEqual("model-Q4_K_M.gguf", data["models"]["llm/test"]["files"][0]["path"])


if __name__ == "__main__":
    unittest.main()
