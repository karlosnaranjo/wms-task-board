"""Pruebas del turno suelto del chat libre (`agent/chat_session.py`: `handle`) y su despacho."""
import json
import os
import threading
import unittest
from unittest import mock

from agent import chat_session as cs, conversation
from agent.api import ApiError
from agent.tests.test_chat import Env, FakeRunner, StubApi, make_context, result_event
from agent.worker import ProcessPrep


def tool_line(name):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": {}}]}})


def make_env(test, lines=None, **kw):
    if lines is None:
        lines = [tool_line("Read"), tool_line("Grep"), tool_line("Read"), result_event("Hola, mira el módulo.")]
    api = StubApi(make_context(allowInternet=False), blobs={"a1": b"PNG", "a3": b"XLSX", "a4": b"EXE"})
    def no_live(job_id):
        raise ApiError(409, "CONVERSATION_NO_LIVE_SESSION", "sin sesión viva")

    api.live_session = no_live  # sin sesión viva: cae al turno suelto
    env = Env(test, FakeRunner(lines, **kw), api)
    env.ctx.payload["processCode"] = cs.CHAT_CODE
    env.run = lambda: cs.handle(env.worker, env.ctx)
    return env


class TurnTest(unittest.TestCase):
    def test_success(self):
        env = make_env(self)
        out = env.run()
        self.assertEqual(out.status, "succeeded")
        self.assertEqual(out.result, {"text": "Hola, mira el módulo.", "toolsUsed": ["Read", "Grep"], "sources": []})
        self.assertFalse(os.path.exists(env.chat_dir))

    def test_argv_read_only_and_model(self):
        env = make_env(self)
        env.ctx.payload["model"] = "opus"
        env.run()
        argv = env.runner.calls[0]["argv"]
        self.assertIn("opus", argv)
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        disallowed = argv[argv.index("--disallowedTools") + 1:]
        for banned in ("Bash", "Edit", "Write"):
            self.assertNotIn(banned, allowed)
            self.assertIn(banned, disallowed)
        self.assertNotIn("--include-partial-messages", argv)

    def test_no_reply(self):
        env = make_env(self, lines=[tool_line("Read")])
        out = env.run()
        self.assertEqual((out.status, out.error), ("failed", "la IA no devolvió respuesta"))
        self.assertFalse(os.path.exists(env.chat_dir))

    def test_nonzero_exit(self):
        out = make_env(self, exit_code=2).run()
        self.assertEqual((out.status, out.error), ("failed", "el proceso terminó con código 2"))

    def test_timeout(self):
        env = make_env(self, block=True)
        with mock.patch.object(conversation, "CHAT_TIMEOUT_SECONDS", 0.4), mock.patch.object(conversation, "WATCH_POLL_SECONDS", 0.05):
            out = env.run()
        self.assertEqual((out.status, out.error), ("failed", "la conversación superó el tiempo máximo"))
        self.assertFalse(os.path.exists(env.chat_dir))

    def test_cancel(self):
        env = make_env(self, block=True)
        threading.Timer(0.3, env.ctx.cancel, args=("server",)).start()
        with mock.patch.object(conversation, "WATCH_POLL_SECONDS", 0.05):
            out = env.run()
        self.assertEqual(out.status, "cancelled")

    def test_account_on_line_is_chained(self):
        env = make_env(self)
        seen = []
        env.worker.prepare_process = lambda job, argv: ProcessPrep(on_line=seen.append)
        out = env.run()
        self.assertEqual(out.result["toolsUsed"], ["Read", "Grep"])
        self.assertTrue(seen)

    def test_dispatch_from_worker(self):
        from agent import worker as worker_mod
        env = make_env(self)
        env.ctx.payload["args"]["chatSessionId"] = "s1"
        env.api.get_process = lambda job_id: {"argv": None, "code": cs.CHAT_CODE}
        out = worker_mod.handle_run_process(env.worker, env.ctx)
        self.assertEqual(out.result["text"], "Hola, mira el módulo.")


if __name__ == "__main__":
    unittest.main()
