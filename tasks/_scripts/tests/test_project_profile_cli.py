"""CLI `kanban_api.py profile show|validate`: sin token ni red."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
API = os.path.join(REPO, ".claude", "skills", "kanban-orchestrator", "scripts", "kanban_api.py")
VALID = os.path.join(REPO, "project-profile.json")


class ProfileCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_cli(self, action, path):
        env = {k: v for k, v in os.environ.items() if not k.startswith("KANBAN_")}
        env["KANBAN_PROFILE"] = path
        env["KANBAN_CONFIG"] = os.path.join(self.tmp.name, "no-existe.json")
        return subprocess.run([sys.executable, API, "profile", action], env=env,
                              capture_output=True, text=True, timeout=30)

    def write(self, data):
        p = os.path.join(self.tmp.name, "p.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return p

    def test_show(self):
        r = self.run_cli("show", VALID)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("project", json.loads(r.stdout))

    def test_validate_ok(self):
        r = self.run_cli("validate", VALID)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "OK"), r.stdout + r.stderr)

    def test_validate_error(self):
        with open(VALID, encoding="utf-8") as f:
            data = json.load(f)
        data["project"] = {}
        r = self.run_cli("validate", self.write(data))
        self.assertEqual(r.returncode, 2)
        self.assertIn("project.key", r.stdout)

    def test_sin_perfil(self):
        missing = os.path.join(self.tmp.name, "nada.json")
        self.assertEqual(json.loads(self.run_cli("show", missing).stdout), {})
        r = self.run_cli("validate", missing)
        self.assertEqual(r.returncode, 0)
        self.assertIn("sin perfil", r.stdout)


if __name__ == "__main__":
    unittest.main()
