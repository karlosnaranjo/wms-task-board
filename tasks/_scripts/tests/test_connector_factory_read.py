"""Conector `factory` (lectura) contra un servidor local falso (sin red externa)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import board_connector  # noqa: E402
from board_connector import ConnectorError  # noqa: E402
from test_board_factory_client import Fake  # noqa: E402  (servidor falso de TASK-2)

COLS = [{"id": "c1", "code": "backlog", "name": "Backlog", "position": 1},
        {"id": "c2", "code": "dev", "name": "En desarrollo", "position": 2},
        {"id": "c3", "code": "done", "name": "Liberado", "position": 3}]
LABELS = [{"id": "l1", "name": "Version"}, {"id": "l2", "name": "ia"}]
CARDS = [{"id": "u1", "number": "7", "title": "A", "columnId": "c2", "labels": [LABELS[1]]},
         {"id": "u2", "number": "8", "title": "B", "columnId": "c1", "labels": []},
         {"id": "u3", "number": "9", "title": "C", "columnId": "c3", "labels": []}]
DETAIL = dict(CARDS[0], description="desc")


class Api(Fake):
    def _handle(self):
        if self.path == "/auth/login" or self.headers.get("Authorization"):
            u = urlparse(self.path)
            p, q = u.path.replace("/projects/proj/board/", ""), parse_qs(u.query)
            if u.path.startswith("/projects/proj/board/"):
                Fake.state.setdefault("paths", []).append(self.path)
                if p == "columns":
                    return self._reply(200, COLS)
                if p == "labels":
                    return self._reply(200, LABELS)
                if p == "cards":
                    page, per = int(q["page"][0]), int(q["perPage"][0])
                    Fake.state["per"] = per
                    size = Fake.state.get("size", per)
                    return self._reply(200, {"data": CARDS[(page - 1) * size:page * size],
                                             "total": 3, "page": page, "perPage": per})
                if p == "cards/by-number/7":
                    return self._reply(200, DETAIL)
                if p.startswith("cards/by-number/"):
                    return self._reply(404, {"message": "no existe"})
                if p == "cards/u1/comments":
                    return self._reply(200, {"data": [
                        {"id": "m1", "body": "hola", "parentId": None, "createdAt": "t1", "kind": "comment", "number": None},
                        {"id": "m2", "body": "err", "parentId": "m1", "createdAt": "t2", "kind": "error", "number": 3}],
                        "total": 2, "page": 1, "perPage": 500})
                if p == "cards/u1/attachments":
                    return self._reply(200, [{"id": "a1", "name": "f.txt", "createdAt": "t"}])
                if p == "cards/u1/attachments/a1/download":
                    return self._reply(200, raw=b"datos")
        return Fake._handle(self)

    do_GET = do_POST = do_PATCH = do_DELETE = _handle


class FactoryReadTest(unittest.TestCase):
    def setUp(self):
        Fake.state = {}
        self.srv = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        os.environ["TB_E"], os.environ["TB_P"] = "a@b.test", "pw"
        self.cfg = {"board_connector": "factory", "tags": {"ia": 1}, "columns": {"liberado": 3},
                    "board_factory": {"base_url": "http://127.0.0.1:%d" % self.srv.server_port,
                                      "project_id": "proj", "email_env": "TB_E", "password_env": "TB_P"},
                    "admin": {"token": "abcdef123456"}}
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def run_op(self, op, *args):
        c = board_connector.get_connector(self.cfg)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            c.run(op, list(args))
        return json.loads(buf.getvalue())

    def test_registered(self):
        self.assertEqual(board_connector.get_connector(self.cfg).name, "factory")

    def test_config_masks(self):
        out = self.run_op("config")
        self.assertEqual(out["admin"]["token"], "***3456")

    def test_board_and_tags(self):
        self.assertEqual(self.run_op("board")["columns"], {"1": "Backlog", "2": "En desarrollo", "3": "Liberado"})
        self.assertEqual(self.run_op("tags"), {"1": "ia", "2": "Version"})

    def test_cards(self):
        out = self.run_op("cards")
        self.assertEqual([c["number"] for c in out], ["7", "8"])  # excluye liberado
        self.assertEqual(Fake.state["per"], 500)
        self.assertTrue(out[0]["managed"])
        self.assertFalse(out[1]["managed"])
        self.assertEqual(out[0]["column_id"], 2)

    def test_cards_paginates(self):
        Fake.state["size"] = 1
        self.assertEqual(len(self.run_op("cards")), 2)

    def test_card(self):
        out = self.run_op("card", "7")
        self.assertEqual((out["description"], out["column_id"]), ("desc", 2))
        self.assertEqual(out["tags"], [{"id": 1, "name": "ia"}])
        self.assertEqual(out["attachments"][0]["id"], "a1")
        self.assertIsNone(self.run_op("card", "99"))

    def test_comments(self):
        out = self.run_op("card-comments", "7")
        self.assertEqual(out[1]["parent_comment_id"], "m1")
        self.assertEqual(out[1]["number"], 3)
        self.assertEqual(self.run_op("card-comments", "99"), [])

    def test_attachments_and_download(self):
        self.assertEqual(self.run_op("attachments", "7")[0]["original_name"], "f.txt")
        with self.assertRaises(ConnectorError):
            self.run_op("attachments", "99")
        dest = os.path.join(self.tmp.name, "out.bin")
        self.assertEqual(self.run_op("attach-download", "a1", dest, "7")["bytes"], 5)
        self.assertEqual(self.run_op("attach-download", "a1", dest)["bytes"], 5)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), b"datos")

    def test_stubs(self):
        self.assertEqual(self.run_op("board-processes"), [])
        self.assertEqual(self.run_op("card-times", "7")["times"], [])
        with self.assertRaises(ConnectorError):
            self.run_op("requirement", "1")
        with self.assertRaises(ConnectorError):
            self.run_op("comment-req", "1", "x")


if __name__ == "__main__":
    unittest.main()
