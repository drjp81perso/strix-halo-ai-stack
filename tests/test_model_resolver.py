#!/usr/bin/env python3
"""Unit tests for GGUF artifact resolution."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import sys
import urllib.parse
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

    def test_rejects_partial_trunk_component(self):
        groups = resolver.group_gguf_files([
            {"rfilename": "strata/trunk40-Uncensored-AD-IQ4_XS.gguf", "size": 40},
            {"rfilename": "complete-Model-Q4_K_M.gguf", "size": 20},
        ])
        self.assertNotIn("IQ4_XS", groups)
        self.assertIn("Q4_K_M", groups)

    def test_groups_unsharded_quantization(self):
        groups = resolver.group_gguf_files([
            {"rfilename": "model-Q4_K_M.gguf", "size": 12},
            {"rfilename": "mmproj-Q8_0.gguf", "size": 2},
        ])
        self.assertEqual("model-Q4_K_M.gguf", groups["Q4_K_M"][0].path)

    def test_ambiguous_same_quant_variants_choose_smallest_artifact(self):
        groups = resolver.group_gguf_files([
            {"rfilename": "model-full-Q4_K_M.gguf", "size": 14},
            {"rfilename": "model-compact-Q4_K_M.gguf", "size": 11},
        ])

        self.assertEqual(
            ["model-compact-Q4_K_M.gguf"],
            [artifact.path for artifact in groups["Q4_K_M"]],
        )

    def test_shards_with_same_quant_but_different_names_do_not_form_a_set(self):
        groups = resolver.group_gguf_files([
            {"rfilename": "alpha-Q4_K_M-00001-of-00002.gguf", "size": 5},
            {"rfilename": "beta-Q4_K_M-00002-of-00002.gguf", "size": 5},
        ])

        self.assertNotIn("Q4_K_M", groups)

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

    def test_resolve_budget_includes_projector(self):
        metadata = {
            "sha": "abc123",
            "siblings": [
                {"rfilename": "model-Q5_K_M.gguf", "size": 10},
                {"rfilename": "model-Q4_K_M.gguf", "size": 8},
                {"rfilename": "mmproj-Q8_0.gguf", "size": 3},
            ],
        }
        with mock.patch.object(resolver, "repository_metadata", return_value=metadata):
            result = resolver.resolve(
                "owner/model",
                budget_bytes=12,
                preferences=("Q5_K_M", "Q4_K_M"),
            )

        self.assertEqual("Q4_K_M", result.quantization)
        self.assertEqual(11, result.total_bytes)

    def test_discover_requests_and_verifies_gguf_repositories(self):
        def fake_hf_json(path):
            if path.startswith("/models?"):
                return [
                    {"id": "owner/weights", "downloads": 4, "likes": 2},
                    {"id": "owner/card-only", "downloads": 9, "likes": 3},
                ]
            if path == "/models/owner/weights?blobs=true":
                return {
                    "siblings": [
                        {"rfilename": "model-Q4_K_M.gguf", "size": 8},
                    ],
                }
            if path == "/models/owner/card-only?blobs=true":
                return {"siblings": [{"rfilename": "README.md", "size": 1}]}
            self.fail(f"Unexpected Hugging Face API path: {path}")

        with mock.patch.object(resolver, "hf_json", side_effect=fake_hf_json) as hf_json:
            rows = resolver.discover("vision", limit=7)

        request_path = hf_json.call_args_list[0].args[0]
        query = urllib.parse.parse_qs(urllib.parse.urlparse(request_path).query)
        self.assertEqual(["gguf"], query["filter"])
        self.assertEqual(["7"], query["limit"])
        self.assertEqual(["owner/weights"], [row["repository"] for row in rows])

    def test_resolve_explicit_whisper_bin(self):
        original = resolver.repository_metadata
        resolver.repository_metadata = lambda _: {
            "sha": "whisper123",
            "siblings": [
                {"rfilename": "ggml-large-v3-turbo-q5_0.bin", "size": 1000},
                {"rfilename": "README.md", "size": 10},
            ],
        }
        try:
            result = resolver.resolve_explicit(
                "ggerganov/whisper.cpp", ["ggml-large-v3-turbo-q5_0.bin"]
            )
        finally:
            resolver.repository_metadata = original
        self.assertEqual("bin", result.format)
        self.assertEqual("ggml-large-v3-turbo-q5_0.bin", result.primary_file)
        self.assertEqual(1000, result.total_bytes)
        self.assertEqual("whisper123", result.revision)

    def test_resolve_explicit_rejects_missing_file(self):
        original = resolver.repository_metadata
        resolver.repository_metadata = lambda _: {"sha": "abc", "siblings": []}
        try:
            with self.assertRaises(ValueError):
                resolver.resolve_explicit("owner/model", ["missing.bin"])
        finally:
            resolver.repository_metadata = original

    def test_profile_budget_uses_explicit_vulkan_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "unified-128gb.env"
            profile.write_text("GPU_MAPPABLE_GIB=96\nPHYSICAL_RAM_GIB=128\n")
            self.assertEqual(int(96 * 0.85 * 1024 ** 3), resolver.profile_budget(profile))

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
