"""PowerShell dotenv synchronization tests use temporary files, never real .env."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/sync_env_template.ps1'
PWSH = shutil.which('pwsh')


@unittest.skipUnless(PWSH, 'PowerShell 7 is required for executable tests')
class SyncEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='env-sync-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.template = self.root / '.env.example'
        self.environment = self.root / '.env'

    @staticmethod
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"

    def run_sync(self, *, what_if=False, script=SCRIPT, defaults=False):
        command = '& ' + self.quote(script)
        if not defaults:
            command += ' -TemplatePath ' + self.quote(self.template)
            command += ' -EnvironmentPath ' + self.quote(self.environment)
        if what_if:
            command += ' -WhatIf'
        command += ' -Confirm:$false | ConvertTo-Json -Compress'
        result = subprocess.run(
            [PWSH, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            return result, None
        return result, json.loads(result.stdout.strip().splitlines()[-1])

    def test_missing_keys_are_appended_existing_values_preserved(self):
        self.template.write_text('A=template\nB=default\n')
        original = b'A=original-secret-123\n'
        self.environment.write_bytes(original)
        result, data = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(original + b'B=default\n', self.environment.read_bytes())
        self.assertEqual(['B'], data['MissingKeys'])
        self.assertEqual(1, data['AddedKeyCount'])
        self.assertNotIn('original-secret-123', result.stdout + result.stderr)
        self.assertNotIn('default', result.stdout)

    def test_second_run_is_byte_identical(self):
        self.template.write_text('A=1\nB=2\n')
        self.environment.write_text('A=custom\n')
        self.run_sync()
        before = self.environment.read_bytes()
        result, data = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(data['Changed'])
        self.assertEqual(before, self.environment.read_bytes())

    def test_empty_existing_value_is_not_overwritten(self):
        self.template.write_text('A=default\n')
        self.environment.write_bytes(b'A=')
        _, data = self.run_sync()
        self.assertFalse(data['Changed'])
        self.assertEqual(b'A=', self.environment.read_bytes())

    def test_export_and_whitespace_are_recognized(self):
        self.template.write_text('A=1\nB=2\n')
        self.environment.write_text(' export A = "custom=keep"\n B = existing\n')
        before = self.environment.read_bytes()
        _, data = self.run_sync()
        self.assertFalse(data['Changed'])
        self.assertEqual(before, self.environment.read_bytes())

    def test_comments_duplicates_and_invalid_keys_are_ignored(self):
        self.template.write_text('#COMMENT=value\nA=first\nA=second\nINVALID.KEY=x\n')
        self.environment.write_text('# Existing comment\n')
        _, data = self.run_sync()
        self.assertEqual(['A'], data['MissingKeys'])
        self.assertEqual('# Existing comment\nA=first\n', self.environment.read_text())

    def test_keys_are_case_sensitive(self):
        self.template.write_text('KEY=upper\nkey=lower\n')
        self.environment.write_text('KEY=custom\n')
        _, data = self.run_sync()
        self.assertEqual(['key'], data['MissingKeys'])

    def test_missing_final_newline_gets_separator(self):
        self.template.write_text('A=1\nB=2\n')
        self.environment.write_bytes(b'A=keep')
        self.run_sync()
        self.assertEqual(b'A=keep\nB=2\n', self.environment.read_bytes())

    def test_crlf_is_preserved(self):
        self.template.write_bytes(b'A=1\r\nB=2\r\n')
        self.environment.write_bytes(b'A=keep\r\n')
        self.run_sync()
        self.assertEqual(b'A=keep\r\nB=2\r\n', self.environment.read_bytes())

    def test_utf16_encoding_is_preserved(self):
        self.template.write_text('A=1\nB=caf\u00e9\n')
        original = 'A=keep\n'.encode('utf-16')
        self.environment.write_bytes(original)
        result, _ = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.environment.read_bytes().startswith(original))
        self.assertEqual('A=keep\nB=caf\u00e9\n', self.environment.read_bytes().decode('utf-16'))

    def test_utf8_bom_is_preserved(self):
        self.template.write_text('A=1\nB=2\n')
        original = b'\xef\xbb\xbfA=keep\n'
        self.environment.write_bytes(original)
        result, _ = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(original + b'B=2\n', self.environment.read_bytes())

    def test_template_values_are_copied_without_execution(self):
        marker = self.root / 'must-not-exist'
        value = 'COMMAND=$(New-Item -Path ' + self.quote(marker) + ')\n'
        self.template.write_text(value)
        self.environment.write_text('')
        result, _ = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(value, self.environment.read_text())
        self.assertNotIn('New-Item', result.stdout)

    def test_what_if_never_changes_files_or_prints_values(self):
        self.template.write_text('TOKEN=template-secret-value\n')
        self.environment.write_bytes(b'# Empty environment\n')
        before = self.environment.read_bytes()
        result, data = self.run_sync(what_if=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(data['Changed'])
        self.assertEqual(0, data['AddedKeyCount'])
        self.assertEqual(before, self.environment.read_bytes())
        self.assertNotIn('template-secret-value', result.stdout + result.stderr)

    def test_literal_paths_with_glob_characters(self):
        folder = self.root / 'config[one]'
        folder.mkdir()
        self.template = folder / '.env.example'
        self.environment = folder / '.env'
        self.template.write_text('A=1\n')
        self.environment.write_text('')
        result, data = self.run_sync()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, data['AddedKeyCount'])

    def test_defaults_use_script_parent_not_directory_contents(self):
        folder = self.root / 'scripts'
        folder.mkdir()
        copy = folder / SCRIPT.name
        shutil.copy2(SCRIPT, copy)
        (folder / 'other.txt').write_text('unrelated')
        self.template.write_text('A=1\n')
        self.environment.write_text('')
        result, data = self.run_sync(script=copy, defaults=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(str(self.environment), data['EnvironmentPath'])
        self.assertEqual(b'A=1\n', self.environment.read_bytes())

    def test_missing_environment_is_not_created(self):
        self.template.write_text('A=1\n')
        result, _ = self.run_sync()
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(self.environment.exists())

    def test_same_template_and_environment_are_rejected(self):
        self.template.write_text('A=1\n')
        self.environment = self.template
        original = self.template.read_bytes()
        result, _ = self.run_sync()
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(original, self.template.read_bytes())


class ValidationDispatchTests(unittest.TestCase):
    def test_powershell_files_have_a_native_parser_branch(self):
        validation = (ROOT / 'scripts/validate').read_text()
        self.assertIn('*.ps1)', validation)
        self.assertIn('Parser]::ParseFile', validation)
