"""check_versions.py y release_config.py respetan version_mode (perfil -> config -> unified)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".claude", "skills", "release-version", "scripts"))


class VersionModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vmode-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for name, ver in (("back", "1.0.0"), ("front", "1.1.0")):
            d = os.path.join(self.tmp, name)
            subprocess.run(["git", "init", "-q", d], check=True)
            with open(os.path.join(d, "package.json"), "w") as f:
                json.dump({"version": ver}, f)
        self.cfg = os.path.join(self.tmp, "config.json")
        with open(self.cfg, "w") as f:
            json.dump({
                "columns": {"ok": 1, "done": 2},
                "liberar_version": {
                    "main_branch": "main", "tag_prefix": "v", "worktree_root": ".rwt",
                    "releasable_repos": {n: {"version_files": ["package.json"], "changelog": "CHANGELOG.md",
                                             "version_group": "g-" + n} for n in ("back", "front")},
                    "kanban": {"pruebas_ok_column": "ok", "liberado_column": "done", "title_prefix_template": "x"},
                    "flags": {"unified_version": True},
                },
            }, f)
        # grupos distintos: en unified, load_config debe exigir grupo único; usamos mismo grupo
        cfg = json.load(open(self.cfg))
        for m in cfg["liberar_version"]["releasable_repos"].values():
            m["version_group"] = "g"
        json.dump(cfg, open(self.cfg, "w"))

    def run_script(self, script, *args, mode=None):
        env = dict(os.environ, RELEASE_CONFIG_PATH=self.cfg, RELEASE_SERVICES_ROOT=self.tmp)
        profile = os.path.join(self.tmp, "no-profile.json")
        if mode:
            profile = os.path.join(self.tmp, "profile.json")
            with open(profile, "w") as f:
                json.dump({"release": {"version_mode": mode}}, f)
        env["KANBAN_PROFILE"] = profile
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args],
                              capture_output=True, text=True, env=env)

    def test_no_profile_unified_differing_fails(self):
        r = self.run_script("check_versions.py")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_profile_unified_differing_fails(self):
        self.assertEqual(self.run_script("check_versions.py", mode="unified").returncode, 1)

    def test_per_repo_differing_ok(self):
        r = self.run_script("check_versions.py", mode="per_repo")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VERSION_back=1.0.0", r.stdout)
        self.assertIn("RESULT status=ok mode=per_repo", r.stdout)

    def test_per_repo_does_not_require_single_group(self):
        cfg = json.load(open(self.cfg))
        cfg["liberar_version"]["releasable_repos"]["front"]["version_group"] = "other"
        json.dump(cfg, open(self.cfg, "w"))
        self.assertEqual(self.run_script("release_config.py", "repos", mode="per_repo").returncode, 0)
        self.assertNotEqual(self.run_script("release_config.py", "repos", mode="unified").returncode, 0)

    def test_unreadable_file_exit_2_in_per_repo(self):
        os.remove(os.path.join(self.tmp, "front", "package.json"))
        self.assertEqual(self.run_script("check_versions.py", mode="per_repo").returncode, 2)

    def test_settings_subcommand(self):
        r = self.run_script("release_config.py", "settings", mode="per_repo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["version_mode"], "per_repo")
        r = self.run_script("release_config.py", "settings")
        self.assertEqual(json.loads(r.stdout), {"delete_merged_branches": False, "version_mode": "unified"})


if __name__ == "__main__":
    unittest.main()
