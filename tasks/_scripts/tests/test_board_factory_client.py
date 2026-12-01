"""Cliente HTTP del tablero de Factory contra un servidor local falso (sin red externa)."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(
    HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")))
import board_factory as bfc  # noqa: E402
from board_connector import ConnectorError  # noqa: E402


class Fake(BaseHTTPRequestHandler):
    state = {}

    def log_message(self, *a):
        pass

    def _reply(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        s = Fake.state
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        s.setdefault("log", []).append((self.command, self.path, self.headers.get("Authorization"),
                                        self.headers.get("Content-Type"), body))
        if self.path == "/auth/login":
            if s.get("twofa"):
                return self._reply(200, {"twoFactorRequired": True, "challengeToken": "x"})
            s["logins"] = s.get("logins", 0) + 1
            return self._reply(200, {"accessToken": "tok%d" % s["logins"]})
        if self.headers.get("Authorization") != "Bearer tok%d" % s.get("valid", 1):
            return self._reply(401, {"message": "expired"})
        if self.path.endswith("/boom"):
            return self._reply(400, {"code": "E", "message": "mensaje del back"})
        if self.path.endswith("/file"):
            return self._reply(200, raw=b"\x00bin")
        return self._reply(200, {"ok": True, "echo": self.path})

    do_GET = do_POST = do_PATCH = do_DELETE = _handle


class ClientTest(unittest.TestCase):
    def setUp(self):
        Fake.state = {}
        self.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.env = {"E": "svc@x.test", "P": "secreto"}
        self.c = bfc.BoardFactoryClient("http://127.0.0.1:%d/" % self.srv.server_port, "proj", "E", "P",
                                        environ=self.env)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_login_and_request(self):
        r = self.c.request("GET", "cards", query={"a": 1, "b": None})
        self.assertEqual(r["echo"], "/projects/proj/board/cards?a=1")
        log = Fake.state["log"]
        self.assertEqual(json.loads(log[0][4]), {"email": "svc@x.test", "password": "secreto"})
        self.assertEqual(log[1][2], "Bearer tok1")

    def test_missing_env(self):
        self.env.clear()
        with self.assertRaises(ConnectorError):
            self.c.login()

    def test_retry_401_once(self):
        self.c.request("GET", "x")
        Fake.state["valid"] = 2
        self.c.request("POST", "x", body={"k": 1})
        self.assertEqual(Fake.state["logins"], 2)
        Fake.state["valid"] = 99  # nunca válido: un solo reintento
        with self.assertRaises(ConnectorError):
            self.c.request("GET", "x")
        self.assertEqual(Fake.state["logins"], 3)

    def test_2fa(self):
        Fake.state["twofa"] = True
        with self.assertRaisesRegex(ConnectorError, "2FA"):
            self.c.request("GET", "x")

    def test_http_error_message(self):
        with self.assertRaisesRegex(ConnectorError, "mensaje del back"):
            self.c.request("GET", "boom")

    def test_connection_error(self):
        c = bfc.BoardFactoryClient("http://127.0.0.1:1", "p", "E", "P", environ=self.env, timeout=2)
        with self.assertRaises(ConnectorError):
            c.request("GET", "x")

    def test_from_config_requires_fields(self):
        with self.assertRaises(ConnectorError):
            bfc.BoardFactoryClient.from_config({"board_factory": {"base_url": "http://x"}})
        c = bfc.BoardFactoryClient.from_config({"board_factory": {
            "base_url": "http://x", "project_id": "p", "email_env": "E", "password_env": "P"}})
        self.assertEqual(c.project_id, "p")

    def test_upload_multipart_and_download(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "a.txt")
            with open(src, "wb") as f:
                f.write(b"hola")
            self.c.upload("cards/1/attachments", src, {"kind": "doc"})
            m, p, _, ct, body = Fake.state["log"][-1]
            self.assertTrue(ct.startswith("multipart/form-data; boundary="))
            self.assertIn(b'name="kind"\r\n\r\ndoc', body)
            self.assertIn(b'filename="a.txt"', body)
            self.assertIn(b"hola", body)
            out = os.path.join(d, "out.bin")
            self.c.download("file", out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"\x00bin")

    def test_mappings(self):
        cols = [{"code": "backlog", "position": 1}, {"code": "done", "position": 7}, {"code": None, "position": 9}]
        self.assertEqual(bfc.columns_by_code(cols), {"backlog": 1, "done": 7})
        self.assertEqual(bfc.column_id(cols[1]), 7)
        tags = [{"name": "bug"}, {"name": "Alfa"}, {"name": "version"}]
        self.assertEqual(bfc.tag_ids(tags), {"Alfa": 1, "bug": 2, "version": 3})
        self.assertEqual(bfc.card_id({"id": "u", "number": 12}), 12)
        self.assertEqual(bfc.card_id({"id": "u", "number": None}), "u")


if __name__ == "__main__":
    unittest.main()
