#!/usr/bin/env python3
"""Tests for hardware profile analysis and application."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("profilectl", ROOT / "scripts/profilectl.py")
profiles = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = profiles
SPEC.loader.exec_module(profiles)


class ProfileTests(unittest.TestCase):
    def test_create_parser_has_no_analyze_only_attributes(self):
        args = profiles.build_parser().parse_args(["create", "--name", "local-test", "--apply"])
        self.assertEqual("create", args.command)
        self.assertFalse(hasattr(args, "json"))
        self.assertFalse(hasattr(args, "write"))

    def test_analyze_parser_has_json_and_write_attributes(self):
        args = profiles.build_parser().parse_args(["analyze", "--json", "--write"])
        self.assertTrue(args.json)
        self.assertTrue(args.write)

    def test_small_memory_does_not_shrink_required_context(self):
        recommendation = profiles.recommend({"physical_bytes": 8 * 1024 ** 3, "cmdline": ""})
        self.assertEqual(1048576, recommendation['LLM_DEFAULT_CONTEXT_SIZE'])
        self.assertEqual(524288, recommendation['LLM_DEFAULT_FIT_CONTEXT'])
        self.assertEqual(524288, recommendation['MIN_FIT_CONTEXT'])
        self.assertTrue(recommendation['warnings'])

    def test_parse_vulkan_heap_bytes(self):
        text = "heap 0 size = 103079215104\nheap 1 size = 34359738368"
        self.assertEqual([103079215104, 34359738368], profiles.parse_vulkan_heaps(text))

    def test_recommend_uses_larger_ttm_ceiling_for_unified_memory(self):
        evidence = {
            "physical_bytes": 30 * 1024 ** 3,
            "cgroup_limit_bytes": 30 * 1024 ** 3,
            "vulkan_max_heap_bytes": int(74.2 * 1024 ** 3),
            "cmdline": "amdttm.pages_limit=27648000",
        }
        result = profiles.recommend(evidence)
        self.assertEqual(128, result["PHYSICAL_RAM_GIB"])
        self.assertAlmostEqual(105.5, result["AMD_TTM_MAPPING_GIB"], places=1)
        self.assertAlmostEqual(105.5, result["GPU_MAPPABLE_GIB"], places=1)
        self.assertEqual(97, result["MODEL_ARTIFACT_BUDGET_GIB"])

    def test_administrator_override_can_set_98_gib_mapping(self):
        evidence = {
            "physical_bytes": 30 * 1024 ** 3,
            "cgroup_limit_bytes": 30 * 1024 ** 3,
            "vulkan_max_heap_bytes": int(74.2 * 1024 ** 3),
            "cmdline": "",
        }
        result = profiles.recommend(evidence, physical_override=128, gpu_override=98)
        self.assertEqual(128, result["PHYSICAL_RAM_GIB"])
        self.assertEqual(98, result["GPU_MAPPABLE_GIB"])
        self.assertEqual(90, result["MODEL_ARTIFACT_BUDGET_GIB"])

    def test_recommend_prefers_measured_vulkan_heap(self):
        evidence = {
            "physical_bytes": 128 * 1024 ** 3,
            "cgroup_limit_bytes": 32 * 1024 ** 3,
            "vulkan_max_heap_bytes": 96 * 1024 ** 3,
            "cmdline": "",
        }
        result = profiles.recommend(evidence)
        self.assertEqual(128, result["PHYSICAL_RAM_GIB"])
        self.assertEqual(32, result["CONTAINER_VISIBLE_RAM_GIB"])
        self.assertEqual(96.0, result["GPU_MAPPABLE_GIB"])
        self.assertEqual(88, result["MODEL_ARTIFACT_BUDGET_GIB"])

    def test_recommend_uses_kernel_mapping_when_vulkan_is_unavailable(self):
        evidence = {
            "physical_bytes": 128 * 1024 ** 3,
            "cgroup_limit_bytes": None,
            "vulkan_max_heap_bytes": None,
            "cmdline": "amdttm.pages_limit=25165824",
        }
        result = profiles.recommend(evidence)
        self.assertGreater(result["GPU_MAPPABLE_GIB"], 90)

    def test_update_env_preserves_other_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("AI_PORT=9292\nGPU_MAPPABLE_GIB=12\n")
            profiles.update_env(path, {"GPU_MAPPABLE_GIB": 96, "HARDWARE_PROFILE": "profiles/local.env"})
            text = path.read_text()
        self.assertIn("AI_PORT=9292", text)
        self.assertIn("GPU_MAPPABLE_GIB=96", text)
        self.assertIn("HARDWARE_PROFILE=profiles/local.env", text)

    def test_profile_validation_is_independent_of_registry(self):
        profiles.validate_profile_values({
            "GPU_MAPPABLE_GIB": "98",
            "MODEL_ARTIFACT_BUDGET_GIB": "90",
            "PHYSICAL_RAM_GIB": "128",
            "CONTAINER_VISIBLE_RAM_GIB": "30",
            "HEAVY_HOST_RESERVE_GB": "7",
        })

    def test_profile_validation_rejects_budget_above_mapping(self):
        with self.assertRaises(ValueError):
            profiles.validate_profile_values({
                "GPU_MAPPABLE_GIB": "90",
                "MODEL_ARTIFACT_BUDGET_GIB": "90",
                "PHYSICAL_RAM_GIB": "128",
                "HEAVY_HOST_RESERVE_GB": "7",
            })

    def test_apply_updates_env_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = root / ".env"
            profile = root / "custom.env"
            env.write_text("AI_PORT=9292\nGPU_MAPPABLE_GIB=12\n")
            profile.write_text("GPU_MAPPABLE_GIB=96\nMODEL_ARTIFACT_BUDGET_GIB=81\n")
            backup = profiles.apply(profile, env_path=env, validate=False)
            values = profiles.environment_values(env)
            self.assertEqual("96", values["GPU_MAPPABLE_GIB"])
            self.assertEqual("81", values["MODEL_ARTIFACT_BUDGET_GIB"])
            self.assertTrue(backup.exists())

    def test_fingerprint_changes_with_vulkan_heap(self):
        base = {
            "hostname": "host", "kernel": "1", "cmdline": "x",
            "physical_bytes": 1, "cgroup_limit_bytes": 1,
            "vulkan_heap_bytes": [1], "gtt_total": [], "llama_devices": "gpu",
        }
        changed = dict(base, vulkan_heap_bytes=[2])
        self.assertNotEqual(profiles.fingerprint(base), profiles.fingerprint(changed))


if __name__ == "__main__":
    unittest.main()
