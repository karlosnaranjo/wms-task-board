"""Pruebas de la investigación en internet del chat libre (`ResearchTracker`) y del ejecutor de requerimientos."""
import json
import unittest
from unittest import mock

from agent import chat, chat_session as cs
from agent.api import ApiClient, ApiError
from agent.tests.fake_factory import FakeFactory
from agent.tests.test_chat import Env, FakeRunner, StubApi, make_context, result_event
from agent.tests.test_chat_session_live import ScriptRunner, delta
from agent.worker import JobContext, ProcessPrep


def tool_use(name, **inp):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})


def tool_result(text):
    return json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}})


def allowed(argv):
    return argv[argv.index("--allowedTools"):argv.index("--disallowedTools")]


class ResearchTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeFactory().start()
        self.addCleanup(self.fake.stop)
        self.job = self.fake.add_job("run_process")
        self.fake.jobs[self.job]["status"] = "running"
        self.set_context()
        for name, value in (("IDLE_SECONDS", 0.5), ("NEXT_WAIT_MS", 100)):
            patcher = mock.patch.object(cs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def set_context(self, **extra):
        self.fake.conversations[self.job] = make_context(attachments=[], audios=[], **extra)

    def env(self, runner):
        api = ApiClient(self.fake.url, self.fake.token, sleep=lambda s: None)
        env = Env(self, runner, api)
        env.worker.prepare_process = lambda job, argv: ProcessPrep()
        env.ctx = JobContext(env.worker, {"id": self.job, "kind": "run_process", "projectId": "proj-1",
                                          "payload": {"processCode": cs.CHAT_CODE}})
        env.ctx.log = lambda line: None
        return env

    def events(self):
        return self.fake.live[self.job]["events"]

    def test_internet_off(self):
        env = self.env(ScriptRunner([[tool_use("WebSearch", query="x"), result_event("Sin web https://a.com/x")]]))
        self.fake.add_live_message(self.job, "hola", allow_internet=False)
        cs.handle(env.worker, env.ctx)
        argv = env.runner.calls[0]["argv"]
        self.assertNotIn("WebSearch", allowed(argv))
        self.assertIn("WebSearch", argv[argv.index("--disallowedTools"):])
        self.assertEqual(self.events(), [])
        self.assertEqual(self.fake.live[self.job]["replies"][0].get("sources", []), [])

    def test_internet_on_events_and_sources(self):
        self.set_context(research={"searchesLeft": 3, "fetchesLeft": 3})
        script = [tool_use("WebSearch", query="python  docs"), tool_result("[Docs](https://docs.python.org/3/) y ftp://no"),
                  tool_use("WebFetch", url="https://example.com/a"),
                  result_event("Ver [Ejemplo](https://example.com/a) y https://otra.dev/z. Listo")]
        env = self.env(ScriptRunner([script]))
        self.fake.add_live_message(self.job, "busca", allow_internet=True)
        cs.handle(env.worker, env.ctx)
        self.assertIn("WebSearch", allowed(env.runner.calls[0]["argv"]))
        self.assertEqual([(e["kind"], e["text"]) for e in self.events()],
                         [("web_search", "python docs"), ("web_fetch", "https://example.com/a")])
        sources = self.fake.live[self.job]["replies"][0]["sources"]
        self.assertEqual([s["url"] for s in sources],
                         ["https://example.com/a", "https://otra.dev/z", "https://docs.python.org/3/"])
        self.assertEqual(sources[0]["title"], "Ejemplo")

    def test_limit_exceeded_cuts_reply(self):
        self.set_context(research={"searchesLeft": 1, "fetchesLeft": 1})
        script = [tool_use("WebSearch", query="uno"), delta("Parcial"), tool_use("WebSearch", query="dos"),
                  tool_use("WebSearch", query="tres"), delta(" no")]
        env = self.env(ScriptRunner([script]))
        self.fake.add_live_message(self.job, "busca", allow_internet=True)
        out = cs.handle(env.worker, env.ctx)
        self.assertEqual(out.status, "succeeded")
        self.assertEqual([e["text"] for e in self.events()], ["uno"])
        self.assertEqual(self.fake.live[self.job]["replies"][0]["text"], "Parcial")

    def test_internet_disabled_409_stops(self):
        env = self.env(ScriptRunner([[delta("Hasta aquí"), tool_use("WebSearch", query="a"), tool_use("WebFetch", url="https://x.com")]]))
        calls = []

        def refuse(job_id, kind, text, sources=None):
            calls.append(kind)
            raise ApiError(409, "CONVERSATION_INTERNET_DISABLED", "off")

        self.fake.add_live_message(self.job, "busca", allow_internet=True)
        with mock.patch.object(env.ctx.api, "research_event", refuse):
            out = cs.handle(env.worker, env.ctx)
        self.assertEqual(calls, ["web_search"])
        self.assertEqual(out.status, "succeeded")
        self.assertEqual(self.fake.live[self.job]["replies"][0]["text"], "Hasta aquí")

    def test_sources_sanitized(self):
        items = [{"title": "t" * 500, "url": "https://a.com/" + "x" * 10}, {"title": "dup", "url": "https://a.com/xxxxxxxxxx"},
                 {"title": "js", "url": "javascript:alert(1)"}, {"title": "largo", "url": "https://b.com/" + "y" * 1000},
                 {"title": "", "url": "http://c.com"}, "no", {"url": 3}]
        items += [{"title": str(i), "url": f"https://z.com/{i}"} for i in range(20)]
        out = cs.clean_sources(items)
        self.assertEqual(len(out), 10)
        self.assertEqual(len(out[0]["title"]), 200)
        self.assertEqual(out[1], {"title": "http://c.com", "url": "http://c.com"})
        self.assertTrue(all(s["url"].startswith(("http://", "https://")) and len(s["url"]) <= 1000 for s in out))

    def test_turn_sources_in_result(self):
        self.fake.live_supported = False
        env = self.env(ScriptRunner([[result_event("Mira https://a.com/p")]]))
        self.set_context(allowInternet=True)
        out = cs.handle(env.worker, env.ctx)
        self.assertEqual(out.result["sources"], [{"title": "https://a.com/p", "url": "https://a.com/p"}])


class RequirementInternetTest(unittest.TestCase):
    def run_chat(self, **extra):
        runner = FakeRunner([tool_use("WebSearch", query="q"), result_event(json.dumps({"summary": "ok", "changes": [], "repos": [],
                                                                                         "questions": [], "cards": []}))])
        api = StubApi(make_context(**extra), blobs={"a1": b"x", "a3": b"x", "a4": b"x"})
        events = []
        api.research_event = lambda job_id, kind, text, sources=None: events.append((kind, text))
        env = Env(self, runner, api)
        env.run()
        return runner.calls[0]["argv"], events

    def test_default_denies_web(self):
        argv, events = self.run_chat()
        self.assertEqual(argv, chat.build_argv(argv[2], (), model=argv[argv.index("--model") + 1]))
        self.assertNotIn("WebSearch", allowed(argv))
        self.assertEqual(events, [])

    def test_allow_internet_enables_web(self):
        argv, events = self.run_chat(allowInternet=True)
        self.assertIn("WebSearch", allowed(argv))
        self.assertIn("WebFetch", allowed(argv))
        self.assertEqual(events, [("web_search", "q")])


if __name__ == "__main__":
    unittest.main()
