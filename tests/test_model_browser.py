#!/usr/bin/env python3
"""Regression tests for model browser add behavior."""
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest
from unittest.mock import patch
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("model_browser", ROOT / "scripts/model-browser.py")
browser = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = browser
SPEC.loader.exec_module(browser)


class BrowserAddTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        (root / "registry").mkdir()
        (root / "tests").mkdir()
        (root / "registry/models.yaml").write_text("schema: 2\nmodels: []\n")
        (root / "tests/planned-models.yaml").write_text("schema: 1\nplanned_tests: {}\n")
        (root / "tests/models.yaml").write_text("schema: 1\ntests: {}\n")
        self.original_root = browser.ROOT
        self.original_registry = browser.REGISTRY_FILE
        browser.ROOT = root
        browser.REGISTRY_FILE = root / "registry/models.yaml"

    def tearDown(self):
        browser.ROOT = self.original_root
        browser.REGISTRY_FILE = self.original_registry
        self.temp.cleanup()

    def model(self):
        return browser.HFModel(
            model_id="owner/Example-GGUF", author="owner", pipeline_tag="text-generation",
            tags=["gguf"], downloads=1, likes=1, created_at="", last_modified="",
            license="apache-2.0", size_gib=20, quantization="Q5_K_M",
        )

    def test_add_repository_without_artifact_selection(self):
        model = self.model()
        model.tags.append("verified-gguf")
        self.assertTrue(browser.add_to_registry(model, "active", "chat"))
        model = yaml.safe_load(browser.REGISTRY_FILE.read_text())["models"][0]
        self.assertFalse(model["enabled"])
        self.assertEqual("experimental", model["track"])
        self.assertNotIn("files", model)
        self.assertEqual("gguf", model["acquisition"]["format"])
        planned = yaml.safe_load((browser.ROOT / "tests/planned-models.yaml").read_text())
        self.assertIn(model["id"], planned["planned_tests"])

    def test_rejects_unverified_fp8_repository(self):
        model = self.model()
        model.model_id = "owner/Example-FP8"
        model.tags = ["safetensors"]
        model.quantization = "FP8"
        self.assertFalse(browser.add_to_registry(model, "experimental", "chat"))
        self.assertEqual([], yaml.safe_load(browser.REGISTRY_FILE.read_text())["models"])

    def test_verified_gguf_filter_rejects_unresolvable_repository(self):
        original = browser.resolver.resolve
        browser.resolver.resolve = lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("no GGUF"))
        try:
            self.assertEqual([], browser.verified_gguf_models([self.model()], None))
        finally:
            browser.resolver.resolve = original

    def test_profile_selection_persists_to_env(self):
        instance = browser.ModelBrowser.__new__(browser.ModelBrowser)
        profiles = browser.load_profiles()
        profile = next(item for item in profiles if item.file.stem == "unified-128gb")
        instance.persist_profile(profile)
        values = browser.load_env_file(browser.ROOT / ".env")
        self.assertTrue(values["HARDWARE_PROFILE"].endswith("profiles/unified-128gb.env"))
        self.assertEqual(96.0, float(values["GPU_MAPPABLE_GIB"]))

    def test_reload_applied_profile_accepts_env_after_late_command_failure(self):
        profile_path = browser.PROFILES_DIR / "unified-128gb.env"
        (browser.ROOT / ".env").write_text(
            f"HARDWARE_PROFILE={profile_path}\nGPU_MAPPABLE_GIB=96\nPHYSICAL_RAM_GIB=128\n"
        )
        instance = browser.ModelBrowser.__new__(browser.ModelBrowser)
        instance.state = browser.ModelBrowserState()
        instance.profiles = []
        self.assertTrue(instance.reload_applied_profile("unified-128gb"))
        self.assertEqual("unified-128gb", instance.state.profile.file.stem)

    def test_reload_applied_profile_rejects_unexpected_name(self):
        (browser.ROOT / ".env").write_text("HARDWARE_PROFILE=profiles/unified-128gb.env\n")
        instance = browser.ModelBrowser.__new__(browser.ModelBrowser)
        instance.state = browser.ModelBrowserState()
        instance.profiles = []
        self.assertFalse(instance.reload_applied_profile("other-profile"))

    def test_select_active_profile_uses_explicit_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("HARDWARE_PROFILE=profiles/unified-128gb.env\n")
            profiles = browser.load_profiles()
            selected = browser.select_active_profile(profiles, path)
            self.assertEqual("unified-128gb", selected.file.stem)

    def test_select_active_profile_accepts_decimal_vulkan_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            profile_path = Path(directory) / "local-aistation.env"
            profile_path.write_text(
                "PHYSICAL_RAM_GIB=128\nGPU_MAPPABLE_GIB=105.5\nMODEL_ARTIFACT_BUDGET_GIB=97\n"
            )
            env_path = Path(directory) / ".env"
            env_path.write_text(
                f"HARDWARE_PROFILE={profile_path}\nPHYSICAL_RAM_GIB=128\nGPU_MAPPABLE_GIB=105.5\n"
            )
            original = browser.PROFILES_DIR
            browser.PROFILES_DIR = Path(directory)
            try:
                loaded = browser.load_profiles()
                selected = browser.select_active_profile(loaded, env_path)
            finally:
                browser.PROFILES_DIR = original
        self.assertIsNotNone(selected)
        self.assertEqual(105.5, selected.gpu_mappable_gib)
        self.assertEqual(97.0, selected.max_model_size_gib)

    def test_select_active_profile_matches_vulkan_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("GPU_MAPPABLE_GIB=96\nPHYSICAL_RAM_GIB=128\n")
            profiles = browser.load_profiles()
            selected = browser.select_active_profile(profiles, path)
            self.assertEqual("unified-128gb", selected.file.stem)

    def test_diagnostic_browser_uses_shared_environment_defaults(self):
        diagnostic = browser._load_local("cache_diagnostic_browser_test", "cache-diagnostic.py")
        values = {
            "CACHE_DIAG_TEST_MODEL": "test/external", "CACHE_DIAG_WORKING_MODEL": "wrong/working", "CACHE_DIAG_ISOLATION": "model",
            "CACHE_DIAG_BASE": "http://127.0.0.1:9999", "CACHE_DIAG_WEBUI_BASE": "http://127.0.0.1:8080",
            "CACHE_DIAG_WEBUI_CHAT_PATH": "/api/v1/chat/completions", "CACHE_DIAG_PROMPT_WORDS": "2048",
            "CACHE_DIAG_REQUEST_TIMEOUT_SECONDS": "90", "CACHE_DIAG_MAX_SECONDS": "1200",
        }
        instance = browser.ModelBrowser.__new__(browser.ModelBrowser)
        instance.state = browser.ModelBrowserState()
        instance.choose_index = lambda *args: 0
        def prompt(label, default=""):
            return "ISOLATED" if "Type ISOLATED" in label else default
        instance.prompt_line = prompt
        captures = []
        job = browser.ROOT / "job"
        with patch.object(browser, "_load_local", return_value=diagnostic), patch.object(diagnostic, "environment", return_value=values), patch.object(diagnostic, "start", side_effect=lambda config: captures.append(config) or job):
            instance.diagnose_context_reuse("work/model")
        result = captures[0]
        self.assertEqual("test/external", result["test_model"])
        self.assertEqual("work/model", result["working_model"])
        self.assertEqual(2048, result["prompt_words"])
        self.assertEqual(90, result["request_timeout"])
        self.assertEqual(1200, result["max_seconds"])
        self.assertEqual("/api/v1/chat/completions", result["webui_chat_path"])
        self.assertTrue(result["confirmed_webui_isolation"])

    def test_add_key_from_registry_opens_huggingface_view(self):
        instance = browser.ModelBrowser.__new__(browser.ModelBrowser)
        instance.state = browser.ModelBrowserState(view="registry", track="active")
        instance.refresh_models = lambda: None
        instance.add_selected()
        self.assertEqual("huggingface", instance.state.view)
        self.assertEqual("experimental", instance.state.track)
        self.assertIn("Select a Hugging Face repository", instance.state.status_message)


if __name__ == "__main__":
    unittest.main()
