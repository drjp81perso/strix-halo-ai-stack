"""Regression tests for CI setup and credential handling."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ci_environment", ROOT / "scripts/ci-environment.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class CIEnvironmentTests(unittest.TestCase):
    def test_random_private_environment_without_placeholder(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            module.create(path)
            first = path.read_text()
            module.create(path)
            second = path.read_text()
            self.assertNotEqual(first, second)
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
            self.assertIn("HF_TOKEN=\n", second)
            self.assertNotIn("replace-with-generated-key-minimum-24-characters", second)
            self.assertNotIn("sk-change-me", second)

    def test_cache_dependency_file_exists(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
        for job in workflow["jobs"].values():
            for step in job.get("steps", []):
                settings = step.get("with", {})
                if settings.get("cache") == "pip":
                    self.assertTrue((ROOT / settings["cache-dependency-path"]).is_file())

    def test_static_workflow_creates_valid_environment(self):
        workflow = (ROOT / ".github/workflows/static-validation.yml").read_text()
        self.assertIn("scripts/ci-environment.py", workflow)
        self.assertNotIn("run: cp .env.example .env", workflow)


if __name__ == "__main__":
    unittest.main()
