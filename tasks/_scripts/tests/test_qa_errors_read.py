"""Lectura unificada: archivo primero, comentarios de respaldo."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import qa_errors as qe  # noqa: E402

COMMENTS = [
    {"id": 1, "parent_comment_id": None, "created_at": "2026-01-01T10:00",
     "message": "### ERROR-QA #1\nFuente: QA (fila 2)\nNo guarda"},
    {"id": 2, "parent_comment_id": 1, "created_at": "2026-01-01T11:00", "message": "Corregido"},
    {"id": 3, "parent_comment_id": None, "created_at": "2026-01-01T12:00",
     "message": "  ### ERROR-QA #2\nFalla el login"},
    {"id": 4, "parent_comment_id": 3, "created_at": "2026-01-01T13:00", "message": " corregido "},
    {"id": 5, "parent_comment_id": 3, "created_at": "2026-01-01T14:00", "message": "Sigue fallando"},
    {"id": 6, "parent_comment_id": None, "created_at": "2026-01-01T15:00", "message": "otro comentario"},
]


class ReadCardErrorsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def test_from_comments(self):
        errs = qe.errors_from_comments(COMMENTS)
        self.assertEqual([e["number"] for e in errs], [1, 2])
        self.assertEqual(errs[0]["status"], "corregido")
        self.assertEqual(errs[0]["source"], "QA (fila 2)")
        self.assertEqual(errs[0]["description"], "No guarda")
        self.assertEqual(errs[1]["status"], "abierto")
        self.assertEqual(errs[1]["evidence"], "—")

    def test_file_wins_even_empty(self):
        calls = []
        qe.add_error(self.root, "P", "desde archivo")
        r = qe.read_card_errors(self.root, "P", lambda: calls.append(1) or COMMENTS)
        self.assertEqual(r["origin"], "file")
        self.assertEqual(len(r["errors"]), 1)
        self.assertEqual(calls, [])
        os.makedirs(os.path.join(self.root, "qa", "Q"))
        open(qe.errors_path(self.root, "Q"), "w").close()
        r = qe.read_card_errors(self.root, "Q", lambda: COMMENTS)
        self.assertEqual((r["origin"], r["errors"]), ("file", []))

    def test_fallback_and_none(self):
        r = qe.read_card_errors(self.root, "P", lambda: COMMENTS)
        self.assertEqual((r["origin"], len(r["errors"])), ("comments", 2))
        self.assertEqual(qe.read_card_errors(self.root, "P"), {"origin": "none", "errors": []})


if __name__ == "__main__":
    unittest.main()
