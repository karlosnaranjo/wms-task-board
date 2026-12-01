"""Scripts de deploy-test: usan la rama de integración del perfil (sin perfil, `develop`)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SKILLS = os.path.join(ROOT, ".claude", "skills")
DEPLOY = os.path.join(SKILLS, "deploy-test", "scripts")
ORCH = os.path.join(SKILLS, "kanban-orchestrator", "scripts")
NAMES = ("rebuild_develop.sh", "sync_server.sh", "check_repo.sh")


def code_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l for l in f.read().splitlines() if not l.lstrip().startswith("#")]


class StaticTests(unittest.TestCase):
    def test_syntax(self):
        for n in NAMES:
            r = subprocess.run(["bash", "-n", os.path.join(DEPLOY, n)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, n + r.stderr)

    def test_no_literal_develop(self):
        for n in NAMES:
            for line in code_lines(os.path.join(DEPLOY, n)):
                self.assertNotIn("origin/develop", line, n)
                self.assertNotRegex(line, r"[\"' ]develop[\"' :]", n + ": " + line)

    def test_uses_integration_branch(self):
        for n in NAMES:
            text = "\n".join(code_lines(os.path.join(DEPLOY, n)))
            self.assertIn("project_stages.py\" integration-branch", text, n)
            self.assertIn("INTEGRATION_BRANCH", text, n)


class CheckRepoFunctional(unittest.TestCase):
    """check_repo.sh en repos git temporales, con un deploy_config.py de relleno (sin config real)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stages-scripts-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        d = os.path.join(self.tmp, ".claude", "skills", "deploy-test", "scripts")
        os.makedirs(d)
        shutil.copy(os.path.join(DEPLOY, "check_repo.sh"), d)
        with open(os.path.join(d, "deploy_config.py"), "w") as f:
            f.write("import sys\nsys.exit(0)\n")
        os.makedirs(os.path.join(self.tmp, ".claude", "skills", "kanban-orchestrator"))
        os.symlink(ORCH, os.path.join(self.tmp, ".claude", "skills", "kanban-orchestrator", "scripts"))
        self.script = os.path.join(d, "check_repo.sh")
        origin = os.path.join(self.tmp, "origin.git")
        self.repo = os.path.join(self.tmp, "repo")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", origin)
        self.git(self.tmp, "clone", "-q", origin, self.repo)
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            self.git(self.repo, "config", k, v)
        self.git(self.repo, "checkout", "-q", "-b", "main")
        self.commit("a")
        self.git(self.repo, "push", "-q", "origin", "main")
        for b in ("test", "feat"):
            self.git(self.repo, "checkout", "-q", "-b", b, "main")
            self.commit(b)
            self.git(self.repo, "push", "-q", "origin", b)
        self.git(self.repo, "checkout", "-q", "main")

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def commit(self, name):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(name)
        self.git(self.repo, "add", name)
        self.git(self.repo, "commit", "-q", "-m", name)

    def run_check(self, profile, base):
        env = dict(os.environ)
        path = os.path.join(self.tmp, "profile.json")
        with open(path, "w") as f:
            json.dump(profile, f)
        env["KANBAN_PROFILE"] = path
        return subprocess.run(["bash", self.script, self.repo, base, "feat"], env=env,
                              capture_output=True, text=True)

    def test_profile_branch(self):
        r = self.run_check({"branches": {"integration": "test"}}, "origin/test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("origin/test", r.stdout)
        r = self.run_check({"branches": {"integration": "test"}}, "origin/main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("origin/test", r.stdout)
        self.assertNotIn("origin/develop", r.stdout)

    def test_default_is_develop(self):
        r = self.run_check({}, "origin/main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("No existe origin/develop", r.stdout)


if __name__ == "__main__":
    unittest.main()
