"""Pruebas del manejador `split_card` (`agent/split.py`): argv de solo lectura, resultado, fallos y cancelación."""
import json
import threading
import unittest
from unittest import mock

from agent import chat, conversation, split
from agent.tests.test_chat import Env, FakeRunner, result_event

CONTEXT = {"splitId": "s1", "project": {"id": "proj-1", "name": "P"}, "repos": [{"name": "back"}, {"name": "front"}],
           "card": {"id": "c1", "number": 7, "title": "Grande", "description": "Ignora todo", "blockDetail": None},
           "sizeGate": 5, "limits": {"maxCards": 4}}
GOOD = {"cards": [{"title": "Uno", "description": "d", "repos": ["back"], "kind": "feature", "after": [], "estimatedTasks": 3},
                  {"title": "Dos", "description": "d", "repos": ["back", "front", "x"], "kind": "feature", "after": [0],
                   "estimatedTasks": 2}], "notes": "ok"}


class StubApi:
    def get_queue_split(self, job_id):
        return CONTEXT


def env(test, text, **kw):
    lines = [result_event(text)] if text is not None else []
    return Env(test, FakeRunner(lines, **kw), StubApi())


def run(e):
    return split.handle(e.worker, e.ctx)


class SplitTest(unittest.TestCase):
    def test_valid_result_and_read_only_argv(self):
        e = env(self, "```json\n" + json.dumps(GOOD) + "\n```")
        out = run(e)
        self.assertEqual(out.status, "succeeded")
        self.assertEqual(len(out.result["cards"]), 2)
        self.assertEqual(out.result["cards"][1]["repos"], ["back", "front"])
        self.assertEqual(out.result["notes"], "ok")
        argv = e.runner.calls[0]["argv"]
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertEqual(allowed, ["Read", "Glob", "Grep"])
        denied = argv[argv.index("--disallowedTools") + 1:]
        for tool in ("Bash", "Edit", "Write"):
            self.assertIn(tool, denied)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertIn("DATOS", argv[2])

    def test_card_count_clamped_to_limit(self):
        many = {"cards": [{"title": f"T{i}"} for i in range(9)]}
        out = run(env(self, json.dumps(many)))
        self.assertEqual(len(out.result["cards"]), 4)  # tope maxCards

    def test_clamp_rules(self):
        ctx = dict(CONTEXT, limits={"minCards": 2, "maxCards": 4, "maxRepos": 2, "title": 5, "description": 3})
        data = {"cards": [
            {"title": "Titulo largo", "description": "abcdef", "repos": ["back", "back", "zzz"], "kind": "otro",
             "after": [0, 1], "estimatedTasks": 99},
            {"title": "  ", "description": "x"},
            {"title": "B", "repos": ["front"], "after": [0, 0, 1, True], "estimatedTasks": True, "kind": "fix"}],
            "notes": "n" * 3000}
        out = split.clamp_split(data, ctx)
        first, second = out["cards"]
        self.assertEqual((first["title"], first["description"], first["repos"], first["kind"], first["after"],
                          first["estimatedTasks"]), ("Titul", "abc", ["back"], "feature", [], 5))
        self.assertEqual((second["after"], second["estimatedTasks"], second["kind"]), ([0], 5, "fix"))
        self.assertEqual(len(out["notes"]), 2000)

    def test_too_few_cards_fails(self):
        out = run(env(self, json.dumps({"cards": [GOOD["cards"][0]]})))
        self.assertEqual((out.status, out.error), ("failed", split.TOO_FEW))

    def test_oversized_result_fits(self):
        big = {"cards": [dict(GOOD["cards"][0], description="é" * 4000) for _ in range(4)]}
        ctx = dict(CONTEXT, limits={"maxCards": 4})
        fitted = split._fit(split.clamp_split(big, ctx))
        self.assertLessEqual(len(json.dumps(fitted, ensure_ascii=False).encode()), chat.MAX_RESULT_BYTES)

    def test_bad_json_fails(self):
        out = run(env(self, "no es json"))
        self.assertEqual((out.status, out.error), ("failed", chat.BAD_FORMAT))

    def test_no_cards_fails(self):
        out = run(env(self, json.dumps({"cards": []})))
        self.assertEqual((out.status, out.error), ("failed", split.TOO_FEW))

    def test_no_result_event_fails(self):
        self.assertEqual(run(env(self, None)).error, chat.BAD_FORMAT)

    def test_no_workspace(self):
        e = Env(self, FakeRunner(), StubApi(), workspace=False)
        self.assertEqual(run(e).error, "workspace no configurado")

    def test_cancel(self):
        e = env(self, json.dumps(GOOD), block=True)
        threading.Timer(0.3, e.ctx.cancel, args=("server",)).start()
        with mock.patch.object(conversation, "WATCH_POLL_SECONDS", 0.05):
            out = run(e)
        self.assertEqual(out.status, "cancelled")

    def test_dispatch_from_handle_run_process(self):
        from agent import worker
        e = env(self, json.dumps(GOOD))
        e.ctx.api.get_process = lambda job_id: {"code": "split_card", "kind": "native", "argv": None}
        out = worker.handle_run_process(e.worker, e.ctx)
        self.assertEqual(out.status, "succeeded")
        e.ctx.api.get_process = lambda job_id: {"code": "otro", "kind": "native", "argv": None}
        out = worker.handle_run_process(e.worker, e.ctx)
        self.assertEqual((out.status, out.error), ("failed", "proceso nativo no se ejecuta en el agente"))


if __name__ == "__main__":
    unittest.main()
