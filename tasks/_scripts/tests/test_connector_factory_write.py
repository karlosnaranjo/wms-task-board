"""Conector `factory` (escritura) contra un servidor local falso con estado (sin red externa)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import board_connector  # noqa: E402
from board_connector import ConnectorError  # noqa: E402
from test_board_factory_client import Fake  # noqa: E402
import test_connector_factory_read as R  # noqa: E402

BASE = "/projects/proj/board/"


class Api(R.Api):
    """Extiende el falso de lectura con escrituras que mutan `Fake.state['card']`."""

    def _handle(self):
        s = Fake.state
        if self.command != "GET" and self.path.startswith(BASE) and self.headers.get("Authorization"):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n)
            p = self.path[len(BASE):]
            s.setdefault("writes", []).append((self.command, p, raw, self.headers.get("Content-Type")))
            body = json.loads(raw) if raw and "json" in (self.headers.get("Content-Type") or "") else {}
            card = s["card"]
            if p == "cards/u1/move":
                card["columnId"] = body["columnId"]
                return self._reply(200, card)
            if p == "cards/u1":
                if not s.get("ignore_labels"):
                    card["labels"] = [lb for lb in R.LABELS if lb["id"] in body["labelIds"]]
                return self._reply(200, card)
            if p == "cards/u1/comments":
                return self._reply(201, {"id": "m9", "body": body["body"], "parentId": body.get("parentId"),
                                         "createdAt": "t9"})
            if p == "cards/u1/attachments":
                return self._reply(201, {"id": "a2", "name": "x.txt", "createdAt": "t"})
            if p == "cards/u1/attachments/a1":
                return self._reply(200, {"ok": True})
            if p == "cards":
                s["created"] = body
                return self._reply(201, {"id": "u1", "number": body.get("number", "50")})
            return self._reply(404, {"message": "no"})
        if self.command == "GET" and self.path.startswith(BASE + "cards/by-number/7"):
            return self._reply(200, Fake.state["card"])
        if self.command == "GET" and self.path == BASE + "cards/u1":
            return self._reply(200, Fake.state["card"])
        return R.Api._handle(self)

    do_GET = do_POST = do_PATCH = do_DELETE = _handle


class FactoryWriteTest(unittest.TestCase):
    def setUp(self):
        Fake.state = {"card": dict(R.DETAIL, labels=list(R.DETAIL["labels"]))}
        self.srv = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        os.environ["TB_E"], os.environ["TB_P"] = "a@b.test", "pw"
        self.cfg = {"board_connector": "factory",
                    "board_factory": {"base_url": "http://127.0.0.1:%d" % self.srv.server_port,
                                      "project_id": "proj", "email_env": "TB_E", "password_env": "TB_P"}}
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

    def writes(self):
        return Fake.state.get("writes", [])

    def test_move(self):
        out = self.run_op("move", "7", "1")
        self.assertEqual(out["column_id"], 1)
        self.assertEqual(json.loads(self.writes()[0][2]), {"columnId": "c1"})
        with self.assertRaises(ConnectorError):
            self.run_op("move", "7", "9")
        with self.assertRaises(ConnectorError):
            self.run_op("move", "99", "1")

    def test_comment_and_parent(self):
        out = self.run_op("comment-card", "7", "hola")
        self.assertEqual(out["id"], "m9")
        self.assertEqual(json.loads(self.writes()[0][2]), {"kind": "comment", "body": "hola"})
        # m2 es un error pero tiene padre en el falso; m1 es comentario: ninguno es error raíz
        with self.assertRaises(ConnectorError):
            self.run_op("comment-card", "7", "r", "m1")
        with self.assertRaises(ConnectorError):
            self.run_op("comment-card", "7", "r", "zzz")
        self.assertEqual(len(self.writes()), 1)

    def test_tags(self):
        out = self.run_op("tag-add", "7", "2")  # Version = 2
        self.assertEqual(sorted(out["tags"]), [1, 2])
        self.assertEqual(json.loads(self.writes()[0][2])["labelIds"], ["l2", "l1"])
        out = self.run_op("tag-remove", "7", "1")
        self.assertEqual(out["tags"], [2])
        with self.assertRaises(ConnectorError):
            self.run_op("tag-add", "7", "9")

    def test_tag_not_applied_exits_3(self):
        Fake.state["ignore_labels"] = True
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            self.run_op("tag-add", "7", "2")
        self.assertEqual(cm.exception.code, 3)

    def test_attach_and_delete(self):
        f = os.path.join(self.tmp.name, "x.txt")
        with open(f, "w") as fh:
            fh.write("hola")
        out = self.run_op("attach", "7", f, "Mi título")
        self.assertEqual((out["id"], out["title"]), ("a2", "Mi título"))
        method, path, raw, ctype = self.writes()[0]
        self.assertIn(b"hola", raw)
        self.assertIn("multipart/form-data", ctype)
        with self.assertRaises(ConnectorError):
            self.run_op("attach", "7", os.path.join(self.tmp.name, "no"))
        self.assertEqual(self.run_op("attach-delete", "a1", "7")["deleted"], "a1")
        self.assertEqual(self.run_op("attach-delete", "a1")["deleted"], "a1")
        self.assertEqual(self.writes()[-1][:2], ("DELETE", "cards/u1/attachments/a1"))
        with self.assertRaises(ConnectorError):
            self.run_op("attach-delete", "nope", "7")

    def test_create_card(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = self.run_op("create-card", "T", "D", "number=50", "tag_ids=1,2", "priority_id=3", "assignee_ids=1")
        self.assertEqual(Fake.state["created"], {"title": "T", "description": "D", "columnId": "c1",
                                                 "labelIds": ["l2", "l1"], "number": "50"})
        self.assertIn("priority_id", err.getvalue())
        self.assertTrue(out["ok"])
        with self.assertRaises(ConnectorError):
            self.run_op("create-card", "T", "D", "number=7")  # ya existe
        with self.assertRaises(ConnectorError):
            self.run_op("create-card", "T", "D", "x=1")


if __name__ == "__main__":
    unittest.main()
