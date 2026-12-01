"""release_settings: precedencia perfil -> config -> valor actual."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "release-version", "scripts", "release_settings.py"))
sys.path.insert(0, os.path.dirname(SCRIPT))
import release_settings as rs  # noqa: E402

NO_UNIFIED = {"liberar_version": {"flags": {"unified_version": False}}}


class ResolveTest(unittest.TestCase):
    def test_profile_wins(self):
        p = {"release": {"delete_merged_branches": True, "version_mode": "per_repo"}}
        self.assertEqual(rs.resolve({}, p), {"delete_merged_branches": True, "version_mode": "per_repo"})
        p = {"release": {"version_mode": "unified"}}
        self.assertEqual(rs.resolve(NO_UNIFIED, p)["version_mode"], "unified")

    def test_no_profile_defaults(self):
        for prof in (None, {}):
            self.assertEqual(rs.resolve({}, prof), {"delete_merged_branches": False, "version_mode": "unified"})

    def test_config_unified_false(self):
        self.assertEqual(rs.resolve(NO_UNIFIED, None)["version_mode"], "per_repo")


class CliTest(unittest.TestCase):
    def run_cli(self, profile_text, *args):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "profile.json")
            if profile_text is not None:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(profile_text)
            env = dict(os.environ, KANBAN_PROFILE=path)
            return subprocess.run([sys.executable, SCRIPT, *args], env=env,
                                  capture_output=True, text=True, timeout=30)

    def test_profile_both_fields(self):
        text = json.dumps({"release": {"delete_merged_branches": True, "version_mode": "per_repo"}})
        r = self.run_cli(text, "show")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {"delete_merged_branches": True, "version_mode": "per_repo"})
        self.assertEqual(self.run_cli(text, "delete-branches").stdout.strip(), "true")
        self.assertEqual(self.run_cli(text, "version-mode").stdout.strip(), "per_repo")

    def test_no_profile_file(self):
        r = self.run_cli(None, "delete-branches")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "false"))

    def test_unreadable_profile_exit_2(self):
        r = self.run_cli("{no es json", "show")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR", r.stderr)


if __name__ == "__main__":
    unittest.main()
