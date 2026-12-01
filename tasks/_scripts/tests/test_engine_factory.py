import contextlib
import importlib.util
import io
import json
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(_HERE, "..", "..", ".."))
_SCRIPT = os.path.join(ROOT, ".claude", "skills", "kanban-orchestrator", "scripts", "engine_manifest.py")
_spec = importlib.util.spec_from_file_location("engine_manifest", _SCRIPT)
em = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(em)


class EngineFactoryTest(unittest.TestCase):
    """Solo lectura sobre el repo real: separación motor/proyecto."""

    def test_validate_sin_errores(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = em.main(["--root", ROOT, "validate"])
        self.assertEqual(code, 0, out.getvalue())

    def test_archivos_del_motor_existen(self):
        files = em.engine_files(ROOT)
        self.assertTrue(files)
        for rel in files:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel)

    def test_project_owned_fuera_del_motor(self):
        files = set(em.engine_files(ROOT))
        for rel in ("config.local.json", "project-profile.json", "CLAUDE.md"):
            self.assertNotIn(rel, files)
        self.assertFalse([f for f in files if f.startswith("plan/")])
        self.assertEqual(em.overlaps(ROOT), [])

    def test_bloqueo_valido(self):
        path = os.path.join(ROOT, "engine-lock.json")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as fh:
            lock = json.load(fh)
        self.assertEqual(lock["schema_version"], 1)
        files = set(em.engine_files(ROOT))
        for rel in lock["files"]:
            self.assertIn(rel, files)


if __name__ == "__main__":
    unittest.main()
