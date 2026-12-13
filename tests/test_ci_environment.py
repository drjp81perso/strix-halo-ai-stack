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

    def test_source_workflow_uses_language_specific_parsers(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("*.py) python -m py_compile", workflow)
        self.assertIn("*.ps1)", workflow)
        self.assertIn("System.Management.Automation.Language.Parser", workflow)
        self.assertIn("*) bash -n", workflow)
        self.assertNotIn("*.ps1) bash -n", workflow)

    def test_power_shell_script_parses_when_pwsh_is_available(self):
        import shutil
        import subprocess
        executable = shutil.which("pwsh")
        if executable is None:
            self.skipTest("pwsh is not installed in this local test environment")
        command = (
            "$tokens=$null; $errors=$null; "
            "[System.Management.Automation.Language.Parser]::ParseFile($env:PS_SCRIPT_FILE,[ref]$tokens,[ref]$errors) > $null; "
            "if ($errors.Count) { exit 1 }"
        )
        environment = dict(__import__("os").environ)
        environment["PS_SCRIPT_FILE"] = str(ROOT / "scripts/sync_env_template.ps1")
        result = subprocess.run([
            executable, "-NoLogo", "-NoProfile", "-NonInteractive",
            "-Command", command,
        ], env=environment)
        self.assertEqual(0, result.returncode)

    def test_static_workflow_creates_valid_environment(self):
        workflow = (ROOT / ".github/workflows/static-validation.yml").read_text()
        self.assertIn("scripts/ci-environment.py", workflow)
        self.assertNotIn("run: cp .env.example .env", workflow)


if __name__ == "__main__":
    unittest.main()
