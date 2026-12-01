"""Pruebas del ejecutor genérico de conversaciones (`agent/conversation.py`)."""
import json
import threading
import unittest
from unittest import mock

from agent import conversation
from agent.config import AgentConfig
from agent.tests.test_chat import Env, FakeRunner, StubApi, make_context, result_event

TOOLS = dict(allowed_tools=("Read",), disallowed_tools=("Bash",))


class PureTest(unittest.TestCase):
    def cfg(self, **kw):
        return AgentConfig(factory_url="http://x", token="t", **kw)

    def test_resolve_model(self):
        self.assertEqual(conversation.resolve_model({"model": "opus"}, self.cfg(default_model="haiku")), "opus")
        self.assertEqual(conversation.resolve_model({}, self.cfg(default_model="haiku")), "haiku")
        self.assertEqual(conversation.resolve_model({}, self.cfg()), "sonnet")
        for bad in ("a b", "x;rm", "", 3, None, "m" * 65):
            self.assertEqual(conversation.resolve_model({"model": bad}, self.cfg(default_model="haiku")), "haiku")

    def test_build_argv(self):
        argv = conversation.build_argv("hola", model="opus", extra_dirs=["/r"], **TOOLS)
        self.assertEqual(argv, ["claude", "-p", "hola", "--model", "opus", "--output-format", "stream-json", "--verbose",
                                "--add-dir", "/r", "--allowedTools", "Read", "--disallowedTools", "Bash"])
        self.assertNotIn("--add-dir", conversation.build_argv("hola", model="sonnet", **TOOLS))

    def test_rejects_skip_permissions(self):
        flag = "--dangerously-skip-permissions"
        for kw in (dict(allowed_tools=(flag,), disallowed_tools=()), dict(allowed_tools=(), disallowed_tools=(flag,)),
                   dict(allowed_tools=("Read",), disallowed_tools=(), extra_dirs=[flag])):
            with self.assertRaises(ValueError):
                conversation.build_argv("p", model="sonnet", **kw)
        with self.assertRaises(ValueError):
            conversation.build_argv("p", model="bad model", **TOOLS)

    def test_final_text_and_echo(self):
        self.assertEqual(conversation.final_text(result_event("x")), "x")
        self.assertIsNone(conversation.final_text("ruido"))
        self.assertTrue(conversation.echoes_prompt(json.dumps({"m": "áé prompt"}), "áé prompt"))
        self.assertFalse(conversation.echoes_prompt("otra", "prompt"))


class RunTest(unittest.TestCase):
    def env(self, **kw):
        runner = FakeRunner([json.dumps({"type": "system"}), result_event("listo")], **kw)
        return Env(self, runner, StubApi(make_context()))

    def go(self, env, **kw):
        prep = env.worker.prep_for(env.ctx.job, ["claude"])
        return conversation.run(env.worker, env.ctx, ["claude", "-p", "prompt"], "prompt", env.project, prep,
                                lambda text: conversation.Outcome.ok({"text": text}), **kw)

    def test_success(self):
        out = self.go(self.env())
        self.assertEqual((out.status, out.result), ("succeeded", {"text": "listo"}))

    def test_exit_code(self):
        out = self.go(self.env(exit_code=2))
        self.assertEqual((out.status, out.error), ("failed", "el proceso terminó con código 2"))

    def test_timeout(self):
        with mock.patch.object(conversation, "WATCH_POLL_SECONDS", 0.05):
            out = self.go(self.env(block=True), timeout=0.3)
        self.assertEqual((out.status, out.error), ("failed", conversation.TIMEOUT_MESSAGE))

    def test_cancel(self):
        env = self.env(block=True)
        threading.Timer(0.3, env.ctx.cancel, args=("server",)).start()
        with mock.patch.object(conversation, "WATCH_POLL_SECONDS", 0.05):
            out = self.go(env)
        self.assertEqual(out.status, "cancelled")


if __name__ == "__main__":
    unittest.main()
