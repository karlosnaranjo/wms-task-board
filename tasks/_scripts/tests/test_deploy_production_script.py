"""deploy_production.sh con un ssh falso local: sin red ni servidores reales."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SCRIPT = os.path.join(REPO, ".claude", "skills", "deploy-production", "scripts", "deploy_production.sh")

FAKE_SSH = """#!/usr/bin/env bash
while [ $# -gt 1 ]; do
  case "$1" in -o|-i) shift 2;; *) break;; esac
done
shift  # user@host
exec bash -c "$1"
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class DeployProductionScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dp-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        t = self.tmp
        self.root = os.path.join(t, "task-board")
        os.makedirs(self.root)
        os.makedirs(os.path.join(t, "back", ".git"))  # repo local exigido por prod_config
        self.bindir = os.path.join(t, "bin")
        os.makedirs(self.bindir)
        fake = os.path.join(self.bindir, "ssh")
        with open(fake, "w") as f:
            f.write(FAKE_SSH)
        os.chmod(fake, 0o755)
        self.key = os.path.join(t, "key")
        open(self.key, "w").close()
        # origin bare + dos clones: uno publica, otro es el "servidor"
        self.origin = os.path.join(t, "origin.git")
        git(t, "init", "-q", "--bare", "-b", "main", self.origin)
        work = os.path.join(t, "work")
        git(t, "clone", "-q", self.origin, work)
        for k, v in (("user.email", "a@b.c"), ("user.name", "t")):
            git(work, "config", k, v)
        self.work = work
        self.commit("one")
        git(work, "push", "-q", "origin", "HEAD:main")
        self.remote_path = os.path.join(t, "srv")
        os.makedirs(self.remote_path)
        self.server = os.path.join(self.remote_path, "back")
        git(t, "clone", "-q", "-b", "main", self.origin, self.server)
        self.prev = git(self.server, "rev-parse", "HEAD")
        self.new = self.commit("two")
        git(work, "push", "-q", "origin", "HEAD:main")

    def commit(self, name):
        with open(os.path.join(self.work, name), "w") as f:
            f.write(name)
        git(self.work, "add", name)
        git(self.work, "commit", "-q", "-m", name)
        return git(self.work, "rev-parse", "HEAD")

    def run_script(self, *args, checks=("true",), production=True):
        envs = {}
        if production:
            envs["production"] = {
                "ssh": {"host": "prod.example", "user": "u", "ssh_key": self.key,
                        "remote_path": self.remote_path},
                "deployable_repos": {"back": {"server_dir": "back"}},
                "checks": list(checks)}
        pp = os.path.join(self.tmp, "profile.json")
        with open(pp, "w", encoding="utf-8") as f:
            json.dump({"environments": envs}, f)
        env = dict(os.environ, DEPLOY_CONFIG_ROOT=self.root, KANBAN_PROFILE=pp,
                   PATH=self.bindir + os.pathsep + os.environ["PATH"])
        return subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=60)

    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", SCRIPT]).returncode, 0)

    def test_skipped_without_profile(self):
        r = self.run_script("--confirmed", "back", production=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("status=skipped", r.stdout)

    def test_requires_confirmation(self):
        r = self.run_script("back")
        self.assertEqual(r.returncode, 5)
        self.assertIn("CONFIRMATION_REQUIRED", r.stdout)
        self.assertEqual(git(self.server, "rev-parse", "HEAD"), self.prev)

    def test_deploys_when_checks_pass(self):
        r = self.run_script("--confirmed", "back")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("status=deployed", r.stdout)
        self.assertIn("CHECK ok true", r.stdout)
        self.assertIn("status=ok", r.stdout)
        self.assertEqual(git(self.server, "rev-parse", "HEAD"), self.new)

    def test_rolls_back_when_check_fails(self):
        r = self.run_script("--confirmed", "back", checks=("false",))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("CHECK fail false", r.stdout)
        self.assertIn("status=rolled_back", r.stdout)
        self.assertEqual(git(self.server, "rev-parse", "HEAD"), self.prev)


if __name__ == "__main__":
    unittest.main()
