import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                       ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import new_project  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = new_project.main(argv)
    return code, out.getvalue(), err.getvalue()


class NewProjectEngineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = os.path.join(self._tmp.name, "nuevo")
        self.src = os.path.join(self._tmp.name, "fuente")
        os.makedirs(os.path.join(self.src, "motor"))
        with open(os.path.join(self.src, "motor", "x.txt"), "w", encoding="utf-8") as f:
            f.write("hola")

    def manifest(self):
        with open(os.path.join(self.src, "engine-manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"schema_version": 1, "engine_version": "1.0.0",
                       "include": ["motor/**"], "exclude": [], "project_owned": []}, f)

    def todo(self, out):
        return [l for l in out.splitlines() if l.startswith("TODO-MANUAL")]

    def test_engine_source_copies_and_locks(self):
        self.manifest()
        code, out, err = run(["--dest", self.dest, "--key", "acme", "--engine-source", self.src])
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "motor", "x.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "engine-lock.json")))
        self.assertNotIn("NEXT engine_sync.py", out)
        self.assertEqual(len(self.todo(out)), 8)

    def test_invalid_source_keeps_skeleton(self):
        code, out, _ = run(["--dest", self.dest, "--key", "acme", "--engine-source", self.src])
        self.assertEqual(code, 2)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "project-profile.json")))
        self.assertEqual(len(self.todo(out)), 8)

    def test_without_source_prints_next(self):
        code, out, _ = run(["--dest", self.dest, "--key", "acme"])
        self.assertEqual(code, 0)
        self.assertIn("NEXT engine_sync.py --root", out)
        self.assertEqual(len(self.todo(out)), 8)


if __name__ == "__main__":
    unittest.main()
