"""prod_config.py: omitido, configurado, rechazos y perfil ilegible."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SCRIPT = os.path.join(REPO, ".claude", "skills", "deploy-production", "scripts", "prod_config.py")
SKIP_MSG = "Sin servidor de producción configurado en el perfil: despliegue a producción omitido."


class ProdConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pc-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = os.path.join(self.tmp, "task-board")
        os.makedirs(self.root)
        os.makedirs(os.path.join(self.tmp, "back", ".git"))
        self.key = os.path.join(self.tmp, "key")
        open(self.key, "w").close()

    def run_cmd(self, cmd, profile=None, raw=None):
        pp = os.path.join(self.tmp, "profile.json")
        if raw is not None:
            with open(pp, "w", encoding="utf-8") as f:
                f.write(raw)
        elif profile is not None:
            with open(pp, "w", encoding="utf-8") as f:
                json.dump(profile, f)
        env = dict(os.environ, DEPLOY_CONFIG_ROOT=self.root, KANBAN_PROFILE=pp)
        return subprocess.run([sys.executable, SCRIPT, cmd], env=env, capture_output=True,
                              text=True, timeout=30)

    def prod(self, **over):
        p = {"ssh": {"host": "prod.example", "user": "u", "ssh_key": self.key, "remote_path": "/srv/prod"},
             "deployable_repos": {"back": {"server_dir": "back"}}, "checks": ["echo ok"]}
        p.update(over)
        return p

    def test_skipped_absent_and_null(self):
        for prof in (None, {"environments": {}}, {"environments": {"production": None}}):
            self.assertEqual(self.run_cmd("status", prof).stdout.strip(), "skipped")
            r = self.run_cmd("repos", prof)
            self.assertEqual(r.returncode, 3)
            self.assertIn(SKIP_MSG, r.stderr)

    def test_configured(self):
        prof = {"environments": {"production": self.prod()}}
        self.assertEqual(self.run_cmd("status", prof).stdout.strip(), "configured")
        cfg = json.loads(self.run_cmd("config", prof).stdout)
        self.assertEqual(cfg["checks"], ["echo ok"])
        self.assertIn("back", cfg["deployable_repos"])
        parts = self.run_cmd("repos", prof).stdout.strip().split("\t")
        self.assertEqual(parts, ["back", os.path.join(self.tmp, "back"), "back"])
        self.assertEqual(self.run_cmd("checks", prof).stdout.strip(), "echo ok")

    def test_server_expands_key(self):
        home = os.path.expanduser("~")
        p = self.prod()
        p["ssh"]["ssh_key"] = "~/k"
        out = self.run_cmd("server", {"environments": {"production": p}}).stdout.split("\n")
        self.assertEqual(out[:4], ["prod.example", "u", os.path.join(home, "k"), "/srv/prod"])

    def test_same_server_as_test(self):
        t = {"ssh": dict(self.prod()["ssh"]), "deployable_repos": {"back": {"server_dir": "back"}}}
        r = self.run_cmd("status", {"environments": {"production": self.prod(), "test": t}})
        self.assertEqual(r.returncode, 1)
        self.assertIn("distinto al de pruebas", r.stderr)

    def test_different_server_ok(self):
        t = {"ssh": dict(self.prod()["ssh"], host="test.example")}
        r = self.run_cmd("status", {"environments": {"production": self.prod(), "test": t}})
        self.assertEqual(r.returncode, 0)

    def test_missing_fields(self):
        p = self.prod()
        del p["ssh"]["user"]
        self.assertEqual(self.run_cmd("status", {"environments": {"production": p}}).returncode, 1)
        p = self.prod()
        p["ssh"]["host"] = "PEGAR_HOST"
        self.assertEqual(self.run_cmd("status", {"environments": {"production": p}}).returncode, 1)
        p = self.prod(deployable_repos={"nope": {"server_dir": "x"}})
        self.assertEqual(self.run_cmd("status", {"environments": {"production": p}}).returncode, 1)
        p = self.prod(deployable_repos={})
        self.assertEqual(self.run_cmd("status", {"environments": {"production": p}}).returncode, 1)

    def test_unreadable_profile(self):
        self.assertEqual(self.run_cmd("status", raw="{no json").returncode, 2)


if __name__ == "__main__":
    unittest.main()
