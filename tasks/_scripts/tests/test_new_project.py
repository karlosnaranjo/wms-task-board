import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                       ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import new_project  # noqa: E402
import project_profile  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = new_project.main(argv)
    return code, out.getvalue(), err.getvalue()


class NewProjectTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = os.path.join(self._tmp.name, "nuevo")

    def load(self):
        with open(os.path.join(self.dest, "project-profile.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_creates_valid_profile_with_defaults(self):
        code, out, _ = run(["--dest", self.dest, "--key", "acme"])
        self.assertEqual(code, 0)
        p = self.load()
        self.assertEqual(project_profile.validate_profile(p), [])
        self.assertEqual(p["project"], {"key": "acme", "name": "Acme"})
        self.assertEqual(p["board"], {"connector": "files", "files": {"dir": "board"}})
        self.assertEqual(p["branches"], {"main": "main", "integration": "develop"})
        self.assertEqual(p["release"]["version_mode"], "unified")
        self.assertEqual(len(p["stages"]["used"]), 8)
        self.assertIn("CREATED", out)
        repos = open(os.path.join(self.dest, "REPOS.md"), encoding="utf-8").read()
        for r in ("task-board", "back", "front"):
            self.assertIn(f"`{r}`", repos)
        for rel in ("CLAUDE.md", "DECISIONS.md", "RISKS.md", "BLOCKED_TASKS.md", ".gitignore",
                    "plan/completed/.gitkeep", "tasks/.gitkeep", "qa/.gitkeep", "board/.gitkeep"):
            self.assertTrue(os.path.exists(os.path.join(self.dest, rel)), rel)
        ign = open(os.path.join(self.dest, ".gitignore"), encoding="utf-8").read()
        self.assertIn("config.local.json", ign)

    def test_admin_connector_has_no_files(self):
        code, _, _ = run(["--dest", self.dest, "--key", "acme", "--connector", "admin", "--repos", "api"])
        self.assertEqual(code, 0)
        p = self.load()
        self.assertNotIn("files", p["board"])
        self.assertEqual(project_profile.validate_profile(p), [])
        self.assertFalse(os.path.exists(os.path.join(self.dest, "board")))

    def test_non_empty_dest_rejected(self):
        os.makedirs(self.dest)
        marker = os.path.join(self.dest, "x.txt")
        open(marker, "w").close()
        code, _, err = run(["--dest", self.dest, "--key", "acme"])
        self.assertEqual(code, 2)
        self.assertEqual(os.listdir(self.dest), ["x.txt"])
        self.assertIn("ERROR", err)

    def test_empty_dest_accepted(self):
        os.makedirs(self.dest)
        self.assertEqual(run(["--dest", self.dest, "--key", "acme"])[0], 0)

    def test_invalid_key(self):
        for key in ("Acme", "a_b", "a b", ""):
            code, _, _ = run(["--dest", self.dest, "--key", key])
            self.assertEqual(code, 2, key)
            self.assertFalse(os.path.exists(self.dest))

    def test_nothing_written_if_profile_invalid(self):
        with mock.patch.object(project_profile, "validate_profile", return_value=["x: mal"]):
            code, _, err = run(["--dest", self.dest, "--key", "acme"])
        self.assertEqual(code, 2)
        self.assertIn("x: mal", err)
        self.assertFalse(os.path.exists(self.dest))

    def test_templates_copied(self):
        run(["--dest", self.dest, "--key", "acme"])
        for rel in ("plan/_template_plan.md", "tasks/_template.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.dest, rel)), rel)

    def test_missing_template_warns(self):
        with mock.patch.object(new_project, "_root", return_value=self._tmp.name):
            code, _, err = run(["--dest", self.dest, "--key", "acme"])
        self.assertEqual(code, 0)
        self.assertIn("AVISO", err)
        self.assertFalse(os.path.exists(os.path.join(self.dest, "tasks", "_template.md")))


if __name__ == "__main__":
    unittest.main()
