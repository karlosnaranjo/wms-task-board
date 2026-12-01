"""errores.md: ida y vuelta, numeración, estados y carpeta insegura."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import qa_errors as qe  # noqa: E402


class QAErrorsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def test_roundtrip_multiline(self):
        errs = [{"number": 1, "status": "abierto", "source": "QA (fila 3)",
                 "description": "línea uno\nlínea dos", "evidence": "a.png\nb.png"},
                {"number": 5, "status": "verificado", "source": "manual",
                 "description": "x", "evidence": "—"}]
        text = qe.render_errors(errs)
        self.assertEqual(qe.parse_errors(text), errs)
        self.assertEqual(qe.render_errors(qe.parse_errors(text)), text)

    def test_empty(self):
        self.assertEqual(qe.read_errors(self.root, "P"), [])
        self.assertEqual(qe.parse_errors(""), [])

    def test_add_numbering_and_status(self):
        a = qe.add_error(self.root, "P", "uno")
        b = qe.add_error(self.root, "P", "dos\ntres", evidence="x.png", source="QA")
        self.assertEqual((a["number"], b["number"]), (1, 2))
        self.assertEqual(a["status"], "abierto")
        self.assertEqual(a["evidence"], "—")
        qe.set_status(self.root, "P", 1, "corregido")
        got = qe.read_errors(self.root, "P")
        self.assertEqual([e["status"] for e in got], ["corregido", "abierto"])
        self.assertEqual(got[1]["description"], "dos\ntres")
        self.assertEqual(qe.add_error(self.root, "P", "c")["number"], 3)
        self.assertTrue(os.path.isfile(qe.errors_path(self.root, "P")))

    def test_invalid(self):
        qe.add_error(self.root, "P", "uno")
        with self.assertRaises(qe.QAErrorsError):
            qe.set_status(self.root, "P", 1, "roto")
        with self.assertRaises(qe.QAErrorsError):
            qe.set_status(self.root, "P", 9, "verificado")
        for bad in ("", "a/b", "..", "x/../y"):
            with self.assertRaises(qe.QAErrorsError):
                qe.add_error(self.root, bad, "d")
            with self.assertRaises(qe.QAErrorsError):
                qe.read_errors(self.root, bad)


if __name__ == "__main__":
    unittest.main()
