"""Conector `factory` (estado local en sidecar) contra el servidor falso, sin red externa."""
import os
import shutil
import tempfile
import unittest

import test_connector_factory_write as W
from board_connector import ConnectorError


class FactoryLocalTest(W.FactoryWriteTest):
    def setUp(self):
        super().setUp()
        self.cfg["board_factory"]["dir"] = os.path.join(self.tmp.name, "local")

    # reutiliza helpers; no repite las pruebas de escritura heredadas
    test_move = test_comment_and_parent = test_tags = test_tag_not_applied_exits_3 = None
    test_attach_and_delete = test_create_card = None

    def card7(self):
        return next((k for k in self.run_op("cards") if k["number"] == "7"), None)

    def test_assign_archive_cards(self):
        self.assertEqual(self.run_op("assign", "7", "3,4")["assignees"], [3, 4])
        self.assertEqual(self.run_op("card", "7")["assignees"][0]["id"], 3)
        self.assertEqual(self.card7()["assignees"], [3, 4])
        self.assertIn("archived_at", self.run_op("archive", "7"))
        self.assertIsNone(self.card7())
        self.assertNotIn("archived_at", self.run_op("unarchive", "7"))
        self.assertIsNotNone(self.card7())
        self.assertEqual(self.run_op("card", "7")["archived_at"], None)
        self.assertEqual(self.writes(), [])  # sin escrituras al API
        with self.assertRaises(ConnectorError):
            self.run_op("assign", "7", "x")
        with self.assertRaises(ConnectorError):
            self.run_op("archive", "99")

    def test_checklists(self):
        ch = self.run_op("checklist", "7", "Pasos")
        self.assertEqual((ch["id"], ch["items"]), (1, []))
        it = self.run_op("checklist-item", "1", "Uno")
        self.assertEqual((it["id"], it["is_done"]), (1, False))
        self.assertEqual(self.run_op("checklist-item", "1", "Dos")["id"], 2)
        out = self.run_op("item-update", "2", "percent=100", "is_done=true")
        self.assertEqual(out, {"ok": True, "id": 2, "title": "Dos"})
        from board_connector_factory import FactoryConnector
        c = FactoryConnector(self.cfg)
        self.assertEqual(c._local("7")["checklists"][0]["items"][1]["percent"], 100)
        for bad in (("item-update", "2", "foo=1"), ("item-update", "2"), ("item-update", "99", "percent=1"),
                    ("checklist-item", "99", "x")):
            with self.assertRaises(ConnectorError):
                self.run_op(*bad)

    def test_move_keeps_sidecar(self):
        self.run_op("assign", "7", "3")
        self.run_op("move", "7", "1")
        self.assertEqual(self.run_op("card", "7")["assignees"][0]["id"], 3)

    def test_invalid_number_and_no_leftovers(self):
        from board_connector_factory import FactoryConnector
        c = FactoryConnector(self.cfg)
        with self.assertRaises(Exception):
            c._local("../x")
        self.run_op("assign", "7", "1")
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "local")), ["7.local.json"])


if __name__ == "__main__":
    unittest.main()
