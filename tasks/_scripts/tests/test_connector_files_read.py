"""Conector de archivos: operaciones de lectura sobre un tablero temporal."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import board_connector  # noqa: E402
import board_connector_files  # noqa: E402
import board_files  # noqa: E402


class FilesReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        d = os.path.join(self.tmp, "b")
        board_files.save_json(os.path.join(d, "board.json"), {
            "id": 1, "name": "X",
            "columns": [{"id": 10, "key": "backlog", "name": "Backlog"},
                        {"id": 20, "key": "liberado", "name": "Liberado"}],
            "tags": [{"id": 5, "name": "ia"}, {"id": 6, "name": "back"}],
            "next_card_id": 5})
        for i, (col, arch) in enumerate([("backlog", False), ("backlog", True), ("liberado", False)], 1):
            board_files.atomic_write(os.path.join(d, "cards", "%d.md" % i), board_files.render_card({
                "id": i, "number": str(i), "title": "T%d" % i, "column": col, "tags": ["ia", "back"],
                "assignees": [3], "order": i, "archived": arch, "description": "desc"}))
        self.cfg = {"board_files": {"dir": d}, "tags": {"ia": 5}, "columns": {"liberado": 20}}
        self.conn = board_connector.get_connector(dict(self.cfg, board_connector="files"))

    def call(self, op, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.conn.run(op, list(args))
        return json.loads(buf.getvalue())

    def test_factory(self):
        self.assertIsInstance(self.conn, board_connector_files.FilesConnector)

    def test_board_tags(self):
        self.assertEqual(self.call("board")["columns"], {"10": "Backlog", "20": "Liberado"})
        self.assertEqual(self.call("tags"), {"5": "ia", "6": "back"})

    def test_cards_excludes_archived_and_released(self):
        cards = self.call("cards")
        self.assertEqual([c["id"] for c in cards], [1])
        c = cards[0]
        self.assertEqual((c["column"], c["tags"], c["assignees"], c["managed"], c["origin"], c["requirement"]),
                         ("Backlog", ["ia", "back"], [3], True, "tarjeta-IA", None))

    def test_card(self):
        c = self.call("card", "1")
        self.assertEqual((c["title"], c["column_id"], c["tags"][0], c["attachments"]), ("T1", 10, {"id": 5, "name": "ia"}, []))
        self.assertIsNone(self.call("card", "99"))
        self.assertEqual(self.call("card-comments", "1"), [])

    def test_requirement_unsupported(self):
        with self.assertRaises(board_connector.ConnectorError):
            self.conn.run("requirement", ["1"])


if __name__ == "__main__":
    unittest.main()
