"""Conector de archivos: operaciones de escritura sobre un tablero temporal."""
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
import board_files  # noqa: E402


class FilesWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        d = os.path.join(self.tmp, "b")
        board_files.save_json(os.path.join(d, "board.json"), {
            "id": 1, "name": "X",
            "columns": [{"id": 10, "key": "backlog", "name": "Backlog"},
                        {"id": 20, "key": "doing", "name": "Doing"}],
            "tags": [{"id": 5, "name": "ia"}, {"id": 6, "name": "back"}],
            "next_card_id": 2})
        board_files.atomic_write(os.path.join(d, "cards", "A-1.md"), board_files.render_card({
            "id": 1, "number": "A-1", "title": "T1", "column": "backlog", "tags": [],
            "assignees": [], "order": 1, "archived": False, "description": "d"}))
        self.d = d
        self.conn = board_connector.get_connector({"board_files": {"dir": d}, "tags": {"ia": 5},
                                                   "board_connector": "files"})

    def call(self, op, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.conn.run(op, list(args))
        return json.loads(buf.getvalue())

    def test_move_and_errors(self):
        self.assertEqual(self.call("move", "A-1", "20")["column_id"], 20)
        with self.assertRaises(board_connector.ConnectorError):
            self.call("move", "A-1", "99")

    def test_comments_thread(self):
        c1 = self.call("comment-card", "1", "hola")
        c2 = self.call("comment-card", "1", "resp", str(c1["id"]))
        self.assertEqual(c2["parent_comment_id"], c1["id"])
        self.assertEqual(len(self.call("card-comments", "1")), 2)

    def test_tag_add_idempotent(self):
        self.call("tag-add", "1", "5")
        out = self.call("tag-add", "1", "5")
        self.assertEqual(out["tags"], ["ia"])
        self.assertEqual(self.call("tag-remove", "1", "5")["tags"], [])

    def test_attach_and_delete(self):
        src = os.path.join(self.tmp, "f.txt")
        with open(src, "w") as f:
            f.write("x")
        a = self.call("attach", "1", src, "Mi archivo")
        self.assertEqual(self.call("attachments", "1")[0]["title"], "Mi archivo")
        out = os.path.join(self.tmp, "out.txt")
        self.call("attach-download", str(a["id"]), out)
        self.assertTrue(os.path.isfile(out))
        self.call("attach-delete", str(a["id"]))
        self.assertEqual(self.call("attachments", "1"), [])
        self.assertEqual(os.listdir(os.path.join(self.d, "cards", "A-1.attachments")), [])

    def test_checklist_and_item_update(self):
        ch = self.call("checklist", "1", "Lista")
        it = self.call("checklist-item", str(ch["id"]), "Paso")
        self.call("item-update", str(it["id"]), "percent=100", "is_done=true")
        saved = board_files.load_json(os.path.join(self.d, "cards", "A-1.checklists.json"), [])
        self.assertTrue(saved[0]["items"][0]["is_done"])
        with self.assertRaises(board_connector.ConnectorError):
            self.call("item-update", str(it["id"]), "bogus=1")

    def test_create_card_order_and_archive(self):
        k = self.call("create-card", "Nueva", "desc", "tag_ids=5", "assignee_ids=3,4")
        self.assertEqual(k["number"], "CARD-2")
        self.assertEqual(k["tags"], ["ia"])
        self.assertEqual(self.conn._find("CARD-2")["order"], 2)
        self.call("assign", "1", "7")
        self.call("archive", "1")
        self.assertEqual([c["id"] for c in self.call("cards")], [2])
        self.call("unarchive", "1")
        self.assertEqual(len(self.call("cards")), 2)

    def test_operations_complete(self):
        missing = set(board_connector.OPERATIONS) - set(self.conn.operations())
        self.assertLessEqual({m if isinstance(m, str) else m[0] for m in missing}, {"requirement", "comment-req"})


if __name__ == "__main__":
    unittest.main()
