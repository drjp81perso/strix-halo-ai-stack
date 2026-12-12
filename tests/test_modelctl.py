#!/usr/bin/env python3
"""Unit tests for registry-authoritative model lifecycle operations."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("modelctl", ROOT / "scripts" / "modelctl.py")
modelctl = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = modelctl
SPEC.loader.exec_module(modelctl)


class ModelctlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        (root / "registry").mkdir()
        (root / "state").mkdir()
        (root / "models").mkdir()
        modelctl.ROOT = root
        modelctl.REGISTRY_PATH = root / "registry/models.yaml"
        modelctl.LOCK_PATH = root / "registry/models.lock.yaml"
        modelctl.STATE_PATH = root / "state/models-installed.yaml"
        modelctl.save_yaml(modelctl.REGISTRY_PATH, {
            "schema": 2,
            "models": [{"id": "llm/test", "source": "owner/test-GGUF", "local_dir": "models/llm/test"}],
        })
        modelctl.save_yaml(modelctl.LOCK_PATH, {
            "schema": 1,
            "models": {
                "llm/test": {
                    "repository": "owner/test-GGUF", "revision": "abc", "format": "gguf",
                    "quantization": "Q5_K_M", "total_bytes": 30, "primary_file": "a-00001-of-00002.gguf",
                    "projector_file": None,
                    "files": [
                        {"path": "a-00001-of-00002.gguf", "size": 10, "role": "weight", "shard": 1, "shard_count": 2},
                        {"path": "a-00002-of-00002.gguf", "size": 20, "role": "weight", "shard": 2, "shard_count": 2},
                    ],
                }
            },
        })
        self.original_model_root = modelctl.model_root
        modelctl.model_root = lambda: root / "models"

    def tearDown(self):
        modelctl.model_root = self.original_model_root
        self.temp.cleanup()

    def test_resolve_dispatches_explicit_non_gguf_file(self):
        original = modelctl.resolver.resolve_explicit
        captured = {}
        resolution = modelctl.resolver.Resolution(
            repository="owner/test-GGUF", revision="abc", format="bin",
            quantization="explicit", total_bytes=10, primary_file="model.bin",
            projector_file=None,
            files=(modelctl.resolver.Artifact("model.bin", 10),),
        )
        modelctl.resolver.resolve_explicit = lambda repo, files: (
            captured.update({"repo": repo, "files": files}) or resolution
        )
        registry = modelctl.load_registry()
        registry["models"][0]["source"] = "owner/non-gguf"
        registry["models"][0]["files"] = ["model.bin"]
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        try:
            result = modelctl.resolve_model("llm/test", None, None, write=False)
        finally:
            modelctl.resolver.resolve_explicit = original
        self.assertEqual("bin", result.format)
        self.assertEqual(["model.bin"], captured["files"])

    def test_resolution_creates_runtime_and_executable_test(self):
        original_resolve = modelctl.resolver.resolve
        result = modelctl.resolver.Resolution(
            repository="owner/test-GGUF", revision="abc", format="gguf",
            quantization="Q5_K_M", total_bytes=10, primary_file="model-Q5_K_M.gguf",
            projector_file=None,
            files=(modelctl.resolver.Artifact("model-Q5_K_M.gguf", 10),),
        )
        modelctl.resolver.resolve = lambda repository, budget: result
        registry = modelctl.load_registry()
        registry["models"][0].update({
            "engine": "llama.cpp-vulkan", "role": "chat",
            "acquisition": {"format": "gguf", "repository": "owner/test-GGUF"},
        })
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        try:
            modelctl.resolve_model("llm/test", None, None)
        finally:
            modelctl.resolver.resolve = original_resolve
        entry = modelctl.model_entry("llm/test")
        self.assertIn("runtime_definition", entry)
        self.assertIn("--model /models/llm/test/model-Q5_K_M.gguf", entry["runtime_definition"]["cmd"])
        self.assertIn("--n-gpu-layers auto", entry["runtime_definition"]["cmd"])
        self.assertIn("--fit on", entry["runtime_definition"]["cmd"])
        self.assertIn("${env.HEAVY_HOST_RESERVE_GB}", entry["runtime_definition"]["cmd"])
        self.assertIn("--reasoning off", entry["runtime_definition"]["cmd"])
        tests = modelctl.load_yaml(modelctl.ROOT / "tests/models.yaml", {"tests": {}})
        self.assertIn("llm/test", tests["tests"])
        self.assertEqual("chat-smoke", tests["tests"]["llm/test"]["kind"])
        self.assertEqual(128, tests["tests"]["llm/test"]["max_tokens"])

    def test_classifies_runtime_failures(self):
        self.assertEqual("invalid-artifact", modelctl.classify_runtime_failure('"response_contract": "fail"', "tensor 'per_layer_token_embd.weight' not found; failed to load model"))
        self.assertEqual("admission-denied", modelctl.classify_runtime_failure("", "admission denied: MemAvailable"))
        self.assertEqual("memory-fit", modelctl.classify_runtime_failure("out of memory", ""))
        self.assertEqual("artifact-path", modelctl.classify_runtime_failure("failed to open model", ""))
        self.assertEqual("unsupported-architecture", modelctl.classify_runtime_failure("unknown model architecture", ""))
        self.assertEqual("test-contract", modelctl.classify_runtime_failure('"status": 200, "qualification_state": "runtime-fail"', "model loaded"))
        self.assertEqual("test-contract", modelctl.classify_runtime_failure("semantic validation failed", ""))
        self.assertEqual("runtime-start", modelctl.classify_runtime_failure("HTTP 500", ""))

    def test_context_policy_keeps_required_capacity(self):
        original = modelctl.load_env
        modelctl.load_env = lambda: {"LLM_DEFAULT_CONTEXT_SIZE": "1048576", "LLM_DEFAULT_FIT_CONTEXT": "524288", "MIN_FIT_CONTEXT": "8192"}
        try:
            self.assertEqual((1048576, 524288), modelctl.context_policy({"id": "llm/test"}))
            with self.assertRaises(ValueError):
                modelctl.context_policy({"id": "llm/test", "target_context": 32768})
            self.assertEqual((32768, 16384), modelctl.context_policy({"id": "llm/test", "target_context": 32768, "required_context": 16384}))
        finally:
            modelctl.load_env = original

    def test_reset_to_candidate_clears_derived_state_and_keeps_files(self):
        model_id = "llm/test"
        registry = modelctl.load_registry()
        registry["models"][0].update({
            "enabled": True, "track": "active", "lifecycle": "executable",
            "test_status": "implemented", "runtime_definition": {"cmd": "x"},
        })
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        modelctl.save_yaml(modelctl.STATE_PATH, {"schema": 1, "models": {model_id: {"status": "verified"}}})
        modelctl.save_yaml(modelctl.ROOT / "state/model-qualifications.yaml", {"schema": 1, "models": {model_id: {"passed": True}}})
        modelctl.save_yaml(modelctl.ROOT / "state/model-promotions.yaml", {"schema": 1, "models": {model_id: {"stage": "restarted"}}})
        modelctl.save_yaml(modelctl.ROOT / "tests/models.yaml", {"schema": 1, "tests": {model_id: {"kind": "chat-smoke"}}})
        directory = modelctl.model_root() / "llm/test"
        directory.mkdir(parents=True)
        artifact = directory / "a-00001-of-00002.gguf"
        artifact.write_bytes(b"keep")
        commands = []
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: commands.append(command)
        try:
            modelctl.reset_to_candidate(model_id, restart=True)
        finally:
            modelctl.run_stack = original_run
        entry = modelctl.model_entry(model_id)
        self.assertFalse(entry["enabled"])
        self.assertEqual("experimental", entry["track"])
        self.assertNotIn("runtime_definition", entry)
        self.assertNotIn(model_id, modelctl.resolver.load_lock(modelctl.LOCK_PATH)["models"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.STATE_PATH, {"models": {}})["models"])
        self.assertIn(model_id, modelctl.load_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"planned_tests": {}})["planned_tests"])
        self.assertTrue(artifact.is_file())
        self.assertIn(["./scripts/start"], commands)

    def test_repair_rebuilds_runtime_and_test_from_lock(self):
        registry = modelctl.load_registry()
        registry["models"][0].update({"engine": "llama.cpp-vulkan", "role": "chat"})
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        modelctl.save_yaml(modelctl.ROOT / "tests/models.yaml", {"schema": 1, "tests": {}})
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: None
        try:
            changes = modelctl.repair_model("llm/test")
        finally:
            modelctl.run_stack = original_run
        entry = modelctl.model_entry("llm/test")
        tests = modelctl.load_yaml(modelctl.ROOT / "tests/models.yaml", {"tests": {}})
        self.assertIn("runtime_definition", entry)
        self.assertIn("llm/test", tests["tests"])
        self.assertIn("runtime definition", changes)
        self.assertIn("executable test", changes)

    def test_reconcile_adds_missing_planned_test_for_other_candidate(self):
        registry = modelctl.load_registry()
        registry["models"].append({
            "id": "llm/other", "enabled": False, "source": "owner/other-GGUF", "role": "chat",
        })
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        modelctl.save_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"schema": 1, "planned_tests": {}})
        changes = modelctl.reconcile_test_manifests()
        planned = modelctl.load_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"planned_tests": {}})
        self.assertIn("llm/other", planned["planned_tests"])
        self.assertIn("added planned test: llm/other", changes)

    def test_reconcile_removes_stale_planned_test_for_promoted_model(self):
        registry = modelctl.load_registry()
        registry["models"][0].update({"enabled": True})
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        modelctl.save_yaml(modelctl.ROOT / "tests/models.yaml", {
            "schema": 1, "tests": {"llm/test": {"kind": "chat-smoke"}},
        })
        modelctl.save_yaml(modelctl.ROOT / "tests/planned-models.yaml", {
            "schema": 1, "planned_tests": {"llm/test": {"kind": "candidate"}},
        })
        modelctl.reconcile_test_manifests(promoted_id="llm/test")
        planned = modelctl.load_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"planned_tests": {}})
        self.assertNotIn("llm/test", planned["planned_tests"])

    def test_promotion_retry_repeats_safe_stages_and_reaches_exposed(self):
        registry = modelctl.load_registry()
        registry["models"][0].update({
            "enabled": True, "track": "active", "runtime_definition": {"cmd": "x"},
        })
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        modelctl.save_yaml(modelctl.ROOT / "tests/models.yaml", {
            "schema": 1, "tests": {"llm/test": {"kind": "chat-smoke"}},
        })
        modelctl.save_yaml(modelctl.ROOT / "state/model-qualifications.yaml", {
            "schema": 1, "models": {"llm/test": {"passed": True}},
        })
        modelctl.save_yaml(modelctl.ROOT / "state/model-promotions.yaml", {
            "schema": 1, "models": {"llm/test": {"stage": "restarted", "error": "old failure"}},
        })
        commands = []
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: commands.append(command)
        try:
            modelctl.promote("llm/test", restart=True)
        finally:
            modelctl.run_stack = original_run
        promotion = modelctl.promotion_state()["models"]["llm/test"]
        self.assertEqual("exposed", promotion["stage"])
        self.assertIsNone(promotion["error"])
        self.assertIn(["./scripts/ai-stack", "models", "--require", "llm/test"], commands)

    def test_promote_requires_qualification(self):
        with self.assertRaises(ValueError):
            modelctl.promote("llm/test", restart=False)

    def test_demote_preserves_installed_state(self):
        registry = modelctl.load_registry()
        registry["models"][0].update({"enabled": True, "track": "active"})
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: None
        try:
            modelctl.demote("llm/test", restart=False)
        finally:
            modelctl.run_stack = original_run
        entry = modelctl.model_entry("llm/test")
        self.assertFalse(entry["enabled"])
        self.assertEqual("balanced", entry["track"])
        self.assertIn("llm/test", modelctl.resolver.load_lock(modelctl.LOCK_PATH)["models"])

    def test_verify_rejects_incomplete_shards(self):
        value = modelctl.locked("llm/test")
        value["files"].pop()
        with self.assertRaises(ValueError):
            modelctl.verify_resolution(value)

    def test_orphan_inventory_uses_lock_manifest(self):
        directory = modelctl.model_root() / "llm/test"
        directory.mkdir(parents=True)
        (directory / "a-00001-of-00002.gguf").write_bytes(b"x")
        (directory / "a-00002-of-00002.gguf").write_bytes(b"x")
        orphan = directory / "old.gguf"
        orphan.write_bytes(b"x")
        self.assertEqual([orphan.resolve()], modelctl.orphans())

    def test_remove_quarantines_locked_files(self):
        directory = modelctl.model_root() / "llm/test"
        directory.mkdir(parents=True)
        (directory / "a-00001-of-00002.gguf").write_bytes(b"x")
        (directory / "a-00002-of-00002.gguf").write_bytes(b"x")
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: None
        try:
            modelctl.remove("llm/test", quarantine_files=True)
        finally:
            modelctl.run_stack = original_run
        self.assertEqual([], modelctl.load_registry()["models"])
        self.assertNotIn("llm/test", modelctl.resolver.load_lock(modelctl.LOCK_PATH)["models"])
        self.assertEqual(2, len(list((modelctl.model_root() / ".trash").rglob("*.gguf"))))

    def test_remove_clears_all_lifecycle_state_and_permits_clean_readd(self):
        model_id = "llm/test"
        modelctl.save_yaml(modelctl.STATE_PATH, {"schema": 1, "models": {model_id: {"status": "verified"}}})
        modelctl.save_yaml(modelctl.ROOT / "state/model-qualifications.yaml", {"schema": 1, "models": {model_id: {"passed": True}}})
        modelctl.save_yaml(modelctl.ROOT / "state/model-promotions.yaml", {"schema": 1, "models": {model_id: {"stage": "restarted"}}})
        modelctl.save_yaml(modelctl.ROOT / "tests/models.yaml", {"schema": 1, "tests": {model_id: {"kind": "chat-smoke"}}})
        modelctl.save_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"schema": 1, "planned_tests": {model_id: {"kind": "candidate"}}})
        original_run = modelctl.run_stack
        modelctl.run_stack = lambda command: None
        try:
            modelctl.remove(model_id)
        finally:
            modelctl.run_stack = original_run
        self.assertNotIn(model_id, modelctl.resolver.load_lock(modelctl.LOCK_PATH)["models"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.STATE_PATH, {"models": {}})["models"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.ROOT / "state/model-qualifications.yaml", {"models": {}})["models"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.ROOT / "state/model-promotions.yaml", {"models": {}})["models"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.ROOT / "tests/models.yaml", {"tests": {}})["tests"])
        self.assertNotIn(model_id, modelctl.load_yaml(modelctl.ROOT / "tests/planned-models.yaml", {"planned_tests": {}})["planned_tests"])
        registry = modelctl.load_registry()
        registry["models"].append({"id": model_id, "source": "owner/new-GGUF"})
        modelctl.save_yaml(modelctl.REGISTRY_PATH, registry)
        self.assertEqual("owner/new-GGUF", modelctl.model_entry(model_id)["source"])


if __name__ == "__main__":
    unittest.main()
