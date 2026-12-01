import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from agent.api import ApiClient, ApiError, ApiNetworkError
from agent.logsafe import MASK, Redactor

TOKEN = "fag_SENTINEL-secret-123"


class FakeServer:
    """Servidor falso: `script` es una lista de (status, cuerpo) que se consume por petición; guarda lo recibido."""

    def __init__(self, script=None, delay=0):
        self.script = list(script or [])
        self.requests = []
        self.delay = delay
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                outer.requests.append({"method": self.command, "path": self.path,
                                       "auth": self.headers.get("Authorization"),
                                       "body": json.loads(raw) if raw else None})
                if outer.delay:
                    import time
                    time.sleep(outer.delay)
                status, body = outer.script.pop(0) if outer.script else (200, {})
                data = json.dumps(body).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = _handle

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


def client(server, **kw):
    kw.setdefault("sleep", lambda s: None)
    return ApiClient(server.url, TOKEN, **kw)


class ApiTest(unittest.TestCase):
    def test_authorization_and_routes(self):
        with FakeServer() as srv:
            c = client(srv)
            c.list_jobs(limit=5)
            c.claim(["run_process"])
            c.claim()
            c.report_status("j1", "failed", error_message="boom")
            c.report_status("j1", "succeeded", result={"resultLine": "ok"})
            c.send_logs("j1", [{"level": "info", "message": "hola"}])
            c.get_process("j1")
            c.get_queue_run("j1")
            c.get_queue_split("j1")
            c.queue_status("j1", {"pidAlive": True, "status": {"schema": 1}})
            c.pick_account(["a"], "session")
            c.pick_account()
            c.report_usage("a1", 0.5, 0.2, "2026-01-01T00:00:00Z")
            c.report_usage("a1", 0.5)
            c.limit_hit("a1", "2026-01-01T00:00:00Z")
            c.limit_hit("a1")
        got = [(r["method"], r["path"], r["body"]) for r in srv.requests]
        self.assertTrue(all(r["auth"] == "Bearer " + TOKEN for r in srv.requests))
        self.assertEqual(got, [
            ("GET", "/agent/jobs?limit=5", None),
            ("POST", "/agent/jobs/claim", {"kinds": ["run_process"]}),
            ("POST", "/agent/jobs/claim", {}),
            ("POST", "/agent/jobs/j1/status", {"status": "failed", "errorMessage": "boom"}),
            ("POST", "/agent/jobs/j1/status", {"status": "succeeded", "result": {"resultLine": "ok"}}),
            ("POST", "/agent/jobs/j1/logs", {"lines": [{"level": "info", "message": "hola"}]}),
            ("GET", "/agent/jobs/j1/process", None),
            ("GET", "/agent/jobs/j1/queue-run", None),
            ("GET", "/agent/jobs/j1/queue-split", None),
            ("POST", "/agent/jobs/j1/queue-status", {"pidAlive": True, "status": {"schema": 1}}),
            ("POST", "/agent/claude-accounts/pick", {"purpose": "session", "excludeIds": ["a"]}),
            ("POST", "/agent/claude-accounts/pick", {}),
            ("POST", "/agent/claude-accounts/a1/usage", {"fiveHour": 0.5, "sevenDay": 0.2, "resetsAt": "2026-01-01T00:00:00Z"}),
            ("POST", "/agent/claude-accounts/a1/usage", {"fiveHour": 0.5}),
            ("POST", "/agent/claude-accounts/a1/limit-hit", {"resetsAt": "2026-01-01T00:00:00Z"}),
            ("POST", "/agent/claude-accounts/a1/limit-hit", {}),
        ])

    def test_claim_returns_body(self):
        with FakeServer([(200, {"job": None}), (200, {"job": {"id": "j1"}})]) as srv:
            c = client(srv)
            self.assertEqual(c.claim(), {"job": None})
            self.assertEqual(c.claim()["job"]["id"], "j1")

    def test_4xx_no_retry_and_typed_error(self):
        with FakeServer([(404, {"code": "JOB_NOT_FOUND", "message": "no existe"}), (200, {})]) as srv:
            with self.assertRaises(ApiError) as ctx:
                client(srv).get_process("j1")
        self.assertEqual((ctx.exception.status, ctx.exception.code, ctx.exception.message),
                         (404, "JOB_NOT_FOUND", "no existe"))
        self.assertEqual(len(srv.requests), 1)

    def test_5xx_retries_then_succeeds(self):
        waits = []
        with FakeServer([(500, {"code": "X", "message": "m"}), (503, {}), (200, {"jobs": []})]) as srv:
            out = client(srv, sleep=waits.append, backoff=1).list_jobs()
        self.assertEqual(out, {"jobs": []})
        self.assertEqual(len(srv.requests), 3)
        self.assertEqual(waits, [1, 2])

    def test_5xx_exhausted_raises_last_error(self):
        with FakeServer([(502, {"code": "BAD", "message": "m"})] * 3) as srv:
            with self.assertRaises(ApiError) as ctx:
                client(srv, retries=2).list_jobs()
        self.assertEqual((ctx.exception.status, ctx.exception.code), (502, "BAD"))
        self.assertEqual(len(srv.requests), 3)

    def test_timeout_retries_then_network_error(self):
        with FakeServer(delay=0.5) as srv:
            with self.assertRaises(ApiNetworkError) as ctx:
                client(srv, timeout=0.1, retries=1).list_jobs()
        self.assertEqual((ctx.exception.status, ctx.exception.code), (0, "NETWORK_ERROR"))
        self.assertGreaterEqual(len(srv.requests), 1)

    def test_connection_refused_is_network_error(self):
        with FakeServer() as srv:
            url = srv.url
        waits = []
        c = ApiClient(url, TOKEN, retries=2, sleep=waits.append, backoff=0.5)
        with self.assertRaises(ApiNetworkError):
            c.list_jobs()
        self.assertEqual(waits, [0.5, 1.0])

    def test_secrets_never_in_errors_or_sent_logs(self):
        red = Redactor()
        body = {"code": "E", "message": f"el token {TOKEN} es malo"}
        with FakeServer([(400, body)]) as srv:
            c = client(srv, redactor=red)
            with self.assertRaises(ApiError) as ctx:
                c.get_process("j1")
        self.assertNotIn(TOKEN, str(ctx.exception))
        self.assertIn(MASK, ctx.exception.message)
        self.assertNotIn(TOKEN, repr(c))

        acct_token = "sk-ant-oat-SENTINEL-acct"
        with FakeServer([(200, {"account": {"id": "a1", "token": acct_token}}), (200, {}), (200, {})]) as srv:
            c = client(srv, redactor=Redactor())
            c.pick_account()
            c.send_logs("j1", [{"level": "info", "message": f"usa {acct_token} y {TOKEN}"}])
            c.report_status("j1", "failed", error_message=f"falló con {acct_token}")
        sent = json.dumps([r["body"] for r in srv.requests[1:]])
        self.assertNotIn(acct_token, sent)
        self.assertNotIn(TOKEN, sent)
        self.assertIn(MASK, sent)

    def test_live_session_routes_and_wait_cap(self):
        with FakeServer([(200, {"conversationId": "c1"}), (200, {"message": None}), (200, {"message": None}),
                         (200, {"seq": 3}), (204, {}), (204, {}),
                         (200, {"seq": 1, "searchesUsed": 1, "fetchesUsed": 0}),
                         (200, {"seq": 2, "searchesUsed": 1, "fetchesUsed": 1})]) as srv:
            c = client(srv)
            self.assertEqual(c.live_session("j1"), {"conversationId": "c1"})
            c.live_next("j1", 99999)
            c.live_next("j1", 1500)
            self.assertEqual(c.live_chunk("j1", "hola")["seq"], 3)
            self.assertIsNone(c.live_reply("j1", "r", result={"a": 1}, sources=[{"url": "u"}]))
            self.assertIsNone(c.live_close("j1"))
            c.research_event("j1", "web_search", "q")
            c.research_event("j1", "web_fetch", "u", sources=[{"url": "u"}])
        base = "/agent/jobs/j1/conversation/"
        self.assertEqual([(r["method"], r["path"], r["body"]) for r in srv.requests], [
            ("POST", base + "session", {}),
            ("GET", base + "next?waitMs=25000", None),
            ("GET", base + "next?waitMs=1500", None),
            ("POST", base + "chunks", {"text": "hola"}),
            ("POST", base + "reply", {"text": "r", "result": {"a": 1}, "sources": [{"url": "u"}]}),
            ("POST", base + "close", {}),
            ("POST", base + "research/events", {"kind": "web_search", "text": "q"}),
            ("POST", base + "research/events", {"kind": "web_fetch", "text": "u", "sources": [{"url": "u"}]}),
        ])

    def test_live_errors_are_api_errors_with_code(self):
        with FakeServer([(404, {"code": "JOB_NOT_FOUND", "message": "x"}),
                         (409, {"code": "CONVERSATION_NO_LIVE_SESSION", "message": "y"}),
                         (409, {"code": "CONVERSATION_PENDING_MESSAGE", "message": "z"})]) as srv:
            c = client(srv)
            with self.assertRaises(ApiError) as e1:
                c.live_next("j1", 0)
            with self.assertRaises(ApiError) as e2:
                c.live_session("j1")
            with self.assertRaises(ApiError) as e3:
                c.live_close("j1")
        self.assertEqual([(e.exception.status, e.exception.code) for e in (e1, e2, e3)],
                         [(404, "JOB_NOT_FOUND"), (409, "CONVERSATION_NO_LIVE_SESSION"),
                          (409, "CONVERSATION_PENDING_MESSAGE")])

    def test_live_flow_against_fake_factory(self):
        from agent.tests.fake_factory import FakeFactory
        with FakeFactory() as fake:
            job = fake.add_job("run_process")
            api = ApiClient(fake.url, fake.token, sleep=lambda s: None)
            with self.assertRaises(ApiError) as e0:
                api.live_session(job)  # sin claim ni conversación
            self.assertEqual(e0.exception.code, "JOB_NOT_FOUND")
            fake.jobs[job]["status"] = "running"
            fake.conversations[job] = {"conversationId": "conv-9"}
            self.assertEqual(api.live_session(job), {"conversationId": "conv-9"})
            self.assertIsNone(api.live_next(job, 50)["message"])
            seq = fake.add_live_message(job, "hola", allow_internet=True)
            msg = api.live_next(job, 50)["message"]
            self.assertEqual((msg["seq"], msg["content"], msg["allowInternet"]), (seq, "hola", True))
            with self.assertRaises(ApiError) as e1:
                api.live_close(job)
            self.assertEqual((e1.exception.status, e1.exception.code), (409, "CONVERSATION_PENDING_MESSAGE"))
            self.assertEqual(api.live_chunk(job, "ab")["seq"], 1)
            self.assertEqual(api.research_event(job, "web_search", "q")["searchesUsed"], 1)
            self.assertEqual(api.research_event(job, "web_fetch", "u")["fetchesUsed"], 1)
            api.live_reply(job, "listo")
            api.live_close(job)
            live = fake.live[job]
            self.assertTrue(live["closed"])
            self.assertEqual(live["replies"], [{"text": "listo"}])
            fake.live_supported = False
            with self.assertRaises(ApiError) as e2:
                api.live_session(job)
            self.assertEqual(e2.exception.code, "CONVERSATION_NO_LIVE_SESSION")


if __name__ == "__main__":
    unittest.main()
