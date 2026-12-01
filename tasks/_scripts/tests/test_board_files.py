"""Almacén de tablero en archivos: ida y vuelta, orden, ids y número inválido."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import board_files as bf  # noqa: E402


def make_card(number, id_, order=0, **kw):
    card = {"id": id_, "number": number, "title": "T", "column": "backlog", "tags": [],
            "assignees": [], "order": order, "archived": False,
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
            "description": ""}
    card.update(kw)
    return card


class BoardFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        bf.save_json(os.path.join(self.root, "board", "board.json"),
                     {"id": 1, "name": "X", "columns": [{"id": 1, "key": "backlog", "name": "B"}],
                      "tags": [], "next_card_id": 1, "next_comment_id": 1,
                      "next_attachment_id": 1, "next_checklist_id": 1})

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip(self):
        card = make_card("7", 7, title="Fix: login: roto", tags=["ia", "back"], assignees=[3, 4],
                         archived=True, description="Línea 1\n\n## Sub\n- a\n- b\n")
        bf.write_card(self.root, card)
        self.assertEqual(bf.read_card(self.root, "7"), card)
        self.assertEqual(bf.read_card(self.root, 7), card)
        self.assertEqual(bf.parse_card(bf.render_card(card)), card)

    def test_round_trip_empty(self):
        card = make_card("8", 8)
        bf.write_card(self.root, card)
        self.assertEqual(bf.read_card(self.root, "8"), card)

    def test_order(self):
        bf.write_card(self.root, make_card("a", 3, order=2))
        bf.write_card(self.root, make_card("b", 2, order=2))
        bf.write_card(self.root, make_card("c", 9, order=1))
        self.assertEqual([c["number"] for c in bf.list_cards(self.root)], ["c", "b", "a"])

    def test_correlative_ids(self):
        board = bf.load_board(self.root)
        self.assertEqual([bf.next_id(board, "card") for _ in range(3)], [1, 2, 3])
        self.assertEqual(bf.next_id(board, "comment"), 1)
        again = bf.load_board(self.root)
        self.assertEqual(bf.next_id(again, "card"), 4)
        self.assertEqual(again["next_comment_id"], 2)
        with self.assertRaises(bf.BoardFilesError):
            bf.next_id(again, "nope")

    def test_invalid_number(self):
        for bad in ("../x", "a/b", "", "..", "a b"):
            with self.assertRaises(bf.BoardFilesError):
                bf.write_card(self.root, make_card(bad, 1))
            with self.assertRaises(bf.BoardFilesError):
                bf.read_card(self.root, bad)

    def test_missing(self):
        with self.assertRaises(bf.BoardFilesError):
            bf.read_card(self.root, "99")


if __name__ == "__main__":
    unittest.main()
