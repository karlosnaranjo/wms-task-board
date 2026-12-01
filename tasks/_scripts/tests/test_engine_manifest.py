import importlib.util
import json
import os
import shutil
import tempfile
import unittest

_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                       ".claude", "skills", "kanban-orchestrator", "scripts", "engine_manifest.py")
_spec = importlib.util.spec_from_file_location("engine_manifest", _SCRIPT)
em = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(em)

MANIFEST = {
    "schema_version": 1, "engine_version": "1.0.0",
    "include": ["tasks/_scripts/**", "docs/flujo-*.md"],
    "exclude": ["**/__pycache__/**", "**/*.pyc", "tasks/_scripts/bases/**"],
    "project_owned": ["CLAUDE.md", "plan/**", "tasks/*/** salvo tasks/_scripts/**"],
}


class EngineManifestTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="engmf-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.manifest(MANIFEST)
        for rel in ("tasks/_scripts/b.py", "tasks/_scripts/a.py", "tasks/_scripts/__pycache__/x.pyc",
                    "tasks/_scripts/bases/z.json", "docs/flujo-uno.md", "docs/otro.md",
                    "CLAUDE.md", "plan/p.md", "tasks/PLAN-1/TASK-1.md"):
            self.write(rel, rel)

    def manifest(self, data):
        self.write("engine-manifest.json", json.dumps(data))

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_include_exclude_and_order(self):
        self.assertEqual(em.engine_files(self.root),
                         ["docs/flujo-uno.md", "tasks/_scripts/a.py", "tasks/_scripts/b.py"])

    def test_symlink_ignored(self):
        os.symlink(os.path.join(self.root, "CLAUDE.md"), os.path.join(self.root, "tasks/_scripts/link.py"))
        self.assertNotIn("tasks/_scripts/link.py", em.engine_files(self.root))

    def test_hash_changes_on_edit(self):
        before = em.file_hashes(self.root)
        self.assertEqual(before, em.file_hashes(self.root))
        self.write("tasks/_scripts/a.py", "cambio")
        after = em.file_hashes(self.root)
        self.assertNotEqual(before["tasks/_scripts/a.py"], after["tasks/_scripts/a.py"])
        self.assertEqual(before["tasks/_scripts/b.py"], after["tasks/_scripts/b.py"])

    def test_no_overlap_then_overlap(self):
        self.assertEqual(em.overlaps(self.root), [])
        self.assertEqual(em.main(["--root", self.root, "validate"]), 0)
        bad = dict(MANIFEST, include=MANIFEST["include"] + ["CLAUDE.md"])
        self.manifest(bad)
        self.assertEqual(em.overlaps(self.root), ["CLAUDE.md"])
        self.assertEqual(em.main(["--root", self.root, "validate"]), 2)

    def test_invalid_manifest(self):
        for bad in ({k: v for k, v in MANIFEST.items() if k != "include"},
                    dict(MANIFEST, exclude="no-lista"),
                    dict(MANIFEST, schema_version="1")):
            self.manifest(bad)
            with self.assertRaises(ValueError) as ctx:
                em.load_manifest(self.root)
            self.assertIn("engine-manifest.json", str(ctx.exception))
        self.write("engine-manifest.json", "{no json")
        self.assertEqual(em.main(["--root", self.root, "list"]), 2)


if __name__ == "__main__":
    unittest.main()
