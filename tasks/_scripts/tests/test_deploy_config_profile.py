"""deploy_config.py: fuente perfil, omitido (exit 3) y legacy."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SCRIPT = os.path.join(REPO, ".claude", "skills", "deploy-test", "scripts", "deploy_config.py")
SKIP_MSG = "Sin servidor de pruebas configurado en el perfil: despliegue a pruebas omitido."


class DeployConfigProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dc-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = os.path.join(self.tmp, "task-board")
        os.makedirs(self.root)
        os.makedirs(os.path.join(self.tmp, "back", ".git"))
        self.key = os.path.join(self.tmp, "key")
        open(self.key, "w").close()

    def run_cmd(self, cmd, profile=None, local=None):
        pp = os.path.join(self.tmp, "profile.json")
        if profile is not None:
            with open(pp, "w", encoding="utf-8") as f:
                json.dump(profile, f)
        if local is not None:
            with open(os.path.join(self.root, "config.local.json"), "w", encoding="utf-8") as f:
                json.dump(local, f)
        env = dict(os.environ, DEPLOY_CONFIG_ROOT=self.root, KANBAN_PROFILE=pp)
        return subprocess.run([sys.executable, SCRIPT, cmd], env=env, capture_output=True,
                              text=True, timeout=30)

    def block(self):
        return {"ssh": {"host": "h.example", "user": "u", "ssh_key": self.key, "remote_path": "/srv/x"},
                "deployable_repos": {"back": {"server_dir": "back"}}}

    def test_profile_complete(self):
        t = self.block()
        t["checks"] = ["curl -f http://x", "ls"]
        p = {"environments": {"test": t}}
        r = self.run_cmd("server", p)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split("\n")[:4], ["h.example", "u", self.key, "/srv/x"])
        self.assertEqual(self.run_cmd("checks", p).stdout.splitlines(), ["curl -f http://x", "ls"])
        self.assertEqual(self.run_cmd("status", p).stdout.strip(), "configured")
        r = self.run_cmd("repos", p)
        self.assertTrue(r.stdout.startswith("back\t"), r.stdout)

    def test_profile_incomplete_repo_missing(self):
        t = self.block()
        t["deployable_repos"] = {"nope": {"server_dir": "n"}}
        r = self.run_cmd("repos", {"environments": {"test": t}})
        self.assertEqual(r.returncode, 1)

    def test_test_null_skipped(self):
        p = {"environments": {"test": None}}
        for cmd in ("config", "repos", "server", "checks"):
            r = self.run_cmd(cmd, p)
            self.assertEqual(r.returncode, 3, cmd)
            self.assertIn(SKIP_MSG, r.stderr)
        r = self.run_cmd("status", p)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "skipped"))

    def test_unconfigured(self):
        r = self.run_cmd("status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("deploy_pruebas sin configurar", r.stderr)

    def test_legacy_without_profile(self):
        local = {"deploy_pruebas": {"server": self.block()["ssh"],
                                    "deployable_repos": {"back": {"server_dir": "back"}}}}
        r = self.run_cmd("server", local=local)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split("\n")[0], "h.example")
        self.assertEqual(self.run_cmd("status").stdout.strip(), "configured")
        self.assertEqual(self.run_cmd("checks").stdout, "")

    def test_null_with_legacy_uses_legacy(self):
        local = {"deploy_pruebas": {"server": self.block()["ssh"],
                                    "deployable_repos": {"back": {"server_dir": "back"}}}}
        r = self.run_cmd("status", {"environments": {"test": None}}, local)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "configured"))

    def test_unreadable_profile(self):
        pp = os.path.join(self.tmp, "profile.json")
        with open(pp, "w") as f:
            f.write("{no json")
        r = self.run_cmd("status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Perfil ilegible", r.stderr)


if __name__ == "__main__":
    unittest.main()
