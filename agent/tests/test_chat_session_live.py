"""Pruebas de la sesión viva del chat libre (`agent/chat_session.py`: `_live_loop`) contra `FakeFactory`."""
import json
import os
import threading
import time
import unittest
from unittest import mock

from agent import chat_session as cs
from agent.api import ApiClient
from agent.tests.fake_factory import FakeFactory
from agent.tests.test_chat import Env, FakeRunner, StubApi, make_context, result_event
from agent.worker import JobContext, ProcessPrep


def delta(text):
    return json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
                                                        "delta": {"type": "text_delta", "text": text}}})


class ScriptRunner(FakeRunner):
    """Un guion de líneas por llamada (la última se repite); repite el prompt como primera línea."""

    def __init__(self, scripts, exit_codes=None, block_on=None):
        super().__init__()
        self.scripts, self.exit_codes, self.block_on = scripts, exit_codes or {}, block_on

    def run(self, argv, cwd, env, limits, on_line, cancel_event, **kw):
        n = len(self.calls)
        self.calls.append({"argv": argv, "cwd": cwd, "env": env})
        self.started.set()
        on_line(argv[argv.index("-p") + 1] if "-p" in argv else argv[1])
        for line in self.scripts[min(n, len(self.scripts) - 1)]:
            on_line(line)
        if self.block_on == n:
            cancel_event.wait(10)
            return {"exit_code": None, "cancelled": True, "result_line": None}
        return {"exit_code": self.exit_codes.get(n, 0), "cancelled": False, "result_line": None}


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeFactory().start()
        self.addCleanup(self.fake.stop)
        self.job = self.fake.add_job("run_process")
        self.fake.jobs[self.job]["status"] = "running"
        self.fake.conversations[self.job] = make_context(attachments=[], audios=[])
        for name, value in (("IDLE_SECONDS", 0.5), ("NEXT_WAIT_MS", 100), ("CHUNK_MIN_CHARS", 10)):
            patcher = mock.patch.object(cs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def env(self, runner):
        api = ApiClient(self.fake.url, self.fake.token, sleep=lambda s: None)
        env = Env(self, runner, api)
        env.worker.prepare_process = lambda job, argv: ProcessPrep()
        env.ctx = JobContext(env.worker, {"id": self.job, "kind": "run_process", "projectId": "proj-1",
                                          "payload": {"processCode": cs.CHAT_CODE}})
        env.logged = []
        env.ctx.log = env.logged.append
        return env

    def test_two_messages_then_idle_close(self):
        runner = ScriptRunner([[delta("Hola "), delta("uno"), result_event("Hola uno")],
                               [delta("Segunda"), result_event("Segunda respuesta")]])
        env = self.env(runner)
        self.fake.add_live_message(self.job, "primero")
        self.fake.add_live_message(self.job, "segundo", allow_internet=True)
        out = cs.handle(env.worker, env.ctx)
        live = self.fake.live[self.job]
        self.assertEqual((out.status, out.result), ("succeeded", {"sessionEnded": True}))
        self.assertEqual([r["text"] for r in live["replies"]], ["Hola uno", "Segunda respuesta"])
        self.assertTrue(live["closed"])
        self.assertEqual(live["queue"], [])
        self.assertEqual(live["chunks"], ["Hola uno", "Segunda"])
        self.assertTrue(all("--include-partial-messages" in c["argv"] for c in runner.calls))
        for call, expected in zip(runner.calls, (False, True)):
            argv = call["argv"]
            self.assertEqual("WebSearch" in argv[argv.index("--allowedTools"):argv.index("--disallowedTools")], expected)
        self.assertFalse(os.path.exists(env.chat_dir))
        for call in runner.calls:  # el prompt nunca llega al log
            self.assertFalse(any(call["argv"][-1] == line or line in call["argv"] for line in env.logged))

    def test_chunks_are_capped(self):
        big = "x" * 4500
        env = self.env(ScriptRunner([[delta(big), result_event(big)]]))
        self.fake.add_live_message(self.job, "largo")
        cs.handle(env.worker, env.ctx)
        sizes = [len(c) for c in self.fake.live[self.job]["chunks"]]
        self.assertEqual(sum(sizes), 4500)
        self.assertTrue(all(s <= cs.CHUNK_MAX_CHARS for s in sizes))

    def test_cancel_mid_reply(self):
        runner = ScriptRunner([[delta("parcial")]], block_on=0)
        env = self.env(runner)
        self.fake.add_live_message(self.job, "primero")
        threading.Thread(target=lambda: (runner.started.wait(5), env.ctx.cancel_event.set()), daemon=True).start()
        out = cs.handle(env.worker, env.ctx)
        self.assertEqual(out.status, "cancelled")
        self.assertEqual(self.fake.live[self.job]["replies"], [])

    def test_fallback_to_single_turn(self):
        self.fake.live_supported = False
        env = self.env(ScriptRunner([[result_event("Turno suelto")]]))
        out = cs.handle(env.worker, env.ctx)
        self.assertEqual((out.status, out.result["text"]), ("succeeded", "Turno suelto"))
        self.assertNotIn("--include-partial-messages", env.runner.calls[0]["argv"])
        self.assertEqual(self.fake.live.get(self.job, {}).get("replies", []), [])

    def test_close_409_returns_to_loop(self):
        env = self.env(ScriptRunner([[result_event("Tarde")]]))
        real_next, state = env.ctx.api.live_next, {"n": 0}

        def next_(job_id, wait_ms=0):
            state["n"] += 1
            if state["n"] == 2:  # llega un mensaje justo después del tiempo de inactividad
                self.fake.add_live_message(self.job, "tarde")
            return real_next(job_id, wait_ms)

        with mock.patch.object(cs, "IDLE_SECONDS", 0), mock.patch.object(env.ctx.api, "live_next", next_):
            real_close, closes = env.ctx.api.live_close, []

            def close(job_id):
                if not closes:
                    self.fake.add_live_message(self.job, "colado")
                closes.append(1)
                return real_close(job_id)

            with mock.patch.object(env.ctx.api, "live_close", close):
                out = cs.handle(env.worker, env.ctx)
        self.assertEqual(out.status, "succeeded")
        self.assertGreaterEqual(len(closes), 2)
        self.assertEqual(self.fake.live[self.job]["queue"], [])
        self.assertGreaterEqual(len(self.fake.live[self.job]["replies"]), 1)

    def test_claude_failure_fails_job_without_reply(self):
        env = self.env(ScriptRunner([[delta("algo")]], exit_codes={0: 2}))
        self.fake.add_live_message(self.job, "primero")
        out = cs.handle(env.worker, env.ctx)
        self.assertEqual((out.status, out.error), ("failed", "el proceso terminó con código 2"))
        self.assertEqual(self.fake.live[self.job]["replies"], [])

    def test_session_max_closes(self):
        env = self.env(ScriptRunner([[result_event("x")]]))
        with mock.patch.object(cs, "SESSION_MAX_SECONDS", 0):
            out = cs.handle(env.worker, env.ctx)
        self.assertEqual(out.result, {"sessionEnded": True})
        self.assertTrue(self.fake.live[self.job]["closed"])


if __name__ == "__main__":
    unittest.main()
