"""delete_merged_branches.sh: borrado opcional de ramas fusionadas, con repos git temporales."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".claude", "skills", "release-version", "scripts"))
SCRIPT = os.path.join(SCRIPTS, "delete_merged_branches.sh")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout


class DeleteBranchesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="delbr-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        self.repo = os.path.join(self.tmp, "back")
        subprocess.run(["git", "clone", "-q", origin, self.repo], check=True, capture_output=True)
        self.commit("base")
        git(self.repo, "push", "-q", "origin", "main")
        # fusionada: feature/merged y develop (integración) apuntan a un ancestro de main
        for b in ("feature/merged", "develop"):
            git(self.repo, "branch", b)
            git(self.repo, "push", "-q", "origin", b)
        # no fusionada: tiene un commit que main no
        git(self.repo, "checkout", "-q", "-b", "feature/open")
        self.commit("open")
        git(self.repo, "push", "-q", "origin", "feature/open")
        git(self.repo, "checkout", "-q", "main")
        self.commit("main2")
        git(self.repo, "push", "-q", "origin", "main")
        self.cfg = os.path.join(self.tmp, "config.json")
        with open(self.cfg, "w") as f:
            json.dump({
                "columns": {"ok": 1, "done": 2},
                "liberar_version": {
                    "main_branch": "main", "tag_prefix": "v", "worktree_root": ".rwt",
                    "releasable_repos": {"back": {"version_files": ["package.json"], "changelog": "CHANGELOG.md", "version_group": "g"}},
                    "kanban": {"pruebas_ok_column": "ok", "liberado_column": "done", "title_prefix_template": "x"},
                },
            }, f)

    def commit(self, msg):
        with open(os.path.join(self.repo, "f.txt"), "a") as f:
            f.write(msg + "\n")
        git(self.repo, "add", "f.txt")
        git(self.repo, "commit", "-q", "-m", msg)

    def run_script(self, *args, enabled=True):
        profile = os.path.join(self.tmp, "profile.json")
        with open(profile, "w") as f:
            json.dump({"release": {"delete_merged_branches": enabled}}, f)
        env = dict(os.environ, RELEASE_CONFIG_PATH=self.cfg, RELEASE_SERVICES_ROOT=self.tmp, KANBAN_PROFILE=profile)
        return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=env)

    def remote_branches(self):
        out = git(self.repo, "ls-remote", "--heads", "origin")
        return {l.split("refs/heads/")[1] for l in out.splitlines()}

    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", SCRIPT]).returncode, 0)

    def test_disabled_does_nothing(self):
        before = self.remote_branches()
        r = self.run_script("feature/merged", enabled=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("BRANCH_DELETE skipped (delete_merged_branches=false)", r.stdout)
        self.assertEqual(self.remote_branches(), before)

    def test_merged_deleted_remote_and_local(self):
        r = self.run_script("feature/merged")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("BRANCH_DELETED repo=back branch=feature/merged", r.stdout)
        self.assertNotIn("feature/merged", self.remote_branches())
        self.assertNotIn("feature/merged", git(self.repo, "branch", "--list", "feature/merged"))

    def test_unmerged_kept(self):
        r = self.run_script("feature/open")
        self.assertIn("BRANCH_KEPT repo=back branch=feature/open (no fusionada)", r.stdout)
        self.assertIn("feature/open", self.remote_branches())

    def test_main_and_integration_never(self):
        r = self.run_script("main", "develop")
        self.assertNotIn("BRANCH_DELETED", r.stdout)
        self.assertTrue({"main", "develop"} <= self.remote_branches())

    def test_dry_run_does_not_delete(self):
        r = self.run_script("--dry-run", "feature/merged")
        self.assertIn("WOULD_DELETE repo=back branch=feature/merged", r.stdout)
        self.assertIn("feature/merged", self.remote_branches())

    def test_branch_in_use_by_worktree_keeps_local(self):
        wt = os.path.join(self.tmp, "wt")
        git(self.repo, "worktree", "add", "-q", wt, "feature/merged")
        r = self.run_script("feature/merged")
        self.assertIn("BRANCH_DELETED", r.stdout)
        self.assertIn("feature/merged", git(self.repo, "branch", "--list", "feature/merged"))


if __name__ == "__main__":
    unittest.main()
