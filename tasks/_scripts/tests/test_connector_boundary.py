"""Frontera del conector: solo los módulos del conector hablan con la API del admin."""
import glob
import os
import re
import unittest

TB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ALLOWED = {"kanban_api.py", "board_connector_admin.py", "board_connector.py", "board_factory.py"}  # board_factory.py: cliente HTTP del conector factory (API de Factory, no del admin)
# Excepción documentada: kanban_release.py (skill release-version) es un cliente HTTP propio del admin para
# crear/actualizar la liberación; no es lectura del tablero y queda fuera del alcance del conector actual.
EXCEPTIONS = {"kanban_release.py"}
PATTERN = re.compile(r"admin_api|import urllib\.request|from urllib import request|urllib\.request")


def _scripts():
    files = glob.glob(os.path.join(TB, ".claude", "**", "*.py"), recursive=True)
    files += glob.glob(os.path.join(TB, "tasks", "_scripts", "*.py"))
    return [f for f in files if "/tests/" not in f and "__pycache__" not in f]


class ConnectorBoundaryTest(unittest.TestCase):
    def test_only_connector_modules_touch_admin_api(self):
        offenders = []
        for f in _scripts():
            name = os.path.basename(f)
            if name in ALLOWED or name in EXCEPTIONS:
                continue
            with open(f, encoding="utf-8") as fh:
                if PATTERN.search(fh.read()):
                    offenders.append(os.path.relpath(f, TB))
        self.assertEqual(offenders, [])

    def test_build_queue_does_not_import_kanban_api(self):
        p = os.path.join(TB, ".claude", "skills", "armar-cola", "scripts", "build_queue.py")
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+kanban_api\b")
        self.assertIn("board_connector", src)


if __name__ == "__main__":
    unittest.main()
