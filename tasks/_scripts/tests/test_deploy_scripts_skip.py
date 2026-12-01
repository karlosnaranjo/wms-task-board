"""Scripts de deploy-test: sintaxis, omitido (exit 3) y comprobaciones referenciadas."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SDIR = os.path.join(REPO, ".claude", "skills", "deploy-test", "scripts")
SCRIPTS = {"check_repo.sh": ["/nonexistent-repo", "origin/main", "feature/x"], "rebuild_develop.sh": ["/nonexistent-repo", "origin/main", "feature/x"],
           "sync_server.sh": ["back"]}


class DeployScriptsSkipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dsk-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = os.path.join(self.tmp, "task-board")
        os.makedirs(self.root)
        self.profile = os.path.join(self.tmp, "profile.json")
        with open(self.profile, "w", encoding="utf-8") as f:
            json.dump({"environments": {"test": None}}, f)

    def test_syntax(self):
        for name in SCRIPTS:
            r = subprocess.run(["bash", "-n", os.path.join(SDIR, name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, name + r.stderr)

    def test_skipped_exit_3(self):
        env = dict(os.environ, DEPLOY_CONFIG_ROOT=self.root, KANBAN_PROFILE=self.profile)
        for name, args in SCRIPTS.items():
            r = subprocess.run(["bash", os.path.join(SDIR, name)] + args, env=env,
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 3, name + r.stdout + r.stderr)
            self.assertIn("despliegue a pruebas omitido", r.stderr, name)

    def test_sync_references_checks(self):
        with open(os.path.join(SDIR, "sync_server.sh"), encoding="utf-8") as f:
            s = f.read()
        self.assertIn("deploy_config.py\" checks", s)
        self.assertIn("exit 4", s)
        self.assertIn("checks_failed", s)


if __name__ == "__main__":
    unittest.main()
