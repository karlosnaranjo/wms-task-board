"""Prueba de punta a punta del chat libre con IA (`chat_session`): `agent.__main__.main` contra el Factory falso.

Un trabajo `run_process` con `processCode "chat_session"` y proceso nativo (`argv: null`) recorre la entrada real del
agente. El `claude` es un script falso en el `PATH` (sin red) que registra con qué lo lanzaron y emite el escenario.
"""
import json
import os
import stat
import unittest
from unittest import mock

from agent import chat_session as cs
from agent.tests.test_chat_end_to_end import context, result_event
from agent.tests.test_end_to_end import ACC_DIR, ACC_TOKEN, PY, E2E
from agent.tests.test_skill_accounts import sha

SECRET_PROMPT = "PREGUNTA-SECRETA-DEL-USUARIO-42"

# Una línea de `probes.jsonl` por lanzamiento; el escenario `calls[n]` (la última se repite) trae `lines` y `sleep`.
CLAUDE = """#!%(python)s
import hashlib, json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
scenario = json.load(open(os.path.join(here, "scenario.json")))
path = os.path.join(here, "probes.jsonl")
n = len(open(path).readlines()) if os.path.exists(path) else 0
token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
with open(path, "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                         "token_sha": hashlib.sha256(token.encode()).hexdigest() if token else None}) + "\\n")
step = scenario["calls"][min(n, len(scenario["calls"]) - 1)]
for line in step["lines"]:
    print(json.dumps(line), flush=True)
if step.get("sleep"):
    time.sleep(step["sleep"])
"""


def delta(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta",
                                              "delta": {"type": "text_delta", "text": text}}}


def tool_use(name, **data):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": data}]}}


class ChatSessionEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.e = E2E(self)
        for name, value in (("IDLE_SECONDS", 0.5), ("NEXT_WAIT_MS", 100), ("CHUNK_MIN_CHARS", 5)):
            patcher = mock.patch.object(cs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, calls):
        e = self.e
        path = os.path.join(e.bin, "claude")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(CLAUDE % {"python": PY})
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        with open(os.path.join(e.bin, "scenario.json"), "w", encoding="utf-8") as fh:
            json.dump({"calls": calls}, fh)
        return e.start()

    def chat_job(self, live=True, model="modelo-catalogo"):
        e = self.e
        e.factory.live_supported = live
        payload = {"processCode": cs.CHAT_CODE, "args": {"chatSessionId": "cs-1", "conversationId": "conv-1"},
                   "model": model}
        job_id = e.factory.add_job("run_process", payload, project_id="proj-1",
                                   process={"argv": None, "kind": "native", "workdir": None})
        ctx = context()
        ctx["attachments"], ctx["audios"] = [], []
        ctx["messages"] = [{"seq": 1, "role": "user", "content": SECRET_PROMPT, "result": None,
                            "attachmentIds": [], "audioIds": []}]
        e.factory.conversations[job_id] = ctx
        return job_id

    def probes(self):
        with open(os.path.join(self.e.bin, "probes.jsonl"), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def test_single_turn(self):
        self.start([{"lines": [delta("Hola "), tool_use("Read", file_path="a.py"), delta("mundo"),
                               result_event("Hola mundo")]}])
        job_id = self.chat_job(live=False)
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        self.assertEqual(job["result"]["text"], "Hola mundo")
        self.assertEqual(job["result"]["toolsUsed"], ["Read"])
        (probe,) = self.probes()
        argv = probe["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "modelo-catalogo")
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertNotIn("--include-partial-messages", argv)
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertEqual(allowed, ["Read", "Glob", "Grep"])
        disallowed = argv[argv.index("--disallowedTools") + 1:]
        for tool in ("Bash", "Edit", "Write"):
            self.assertIn(tool, disallowed)
        self.assertIn(SECRET_PROMPT, argv[argv.index("-p") + 1])
        self.assertEqual(probe["token_sha"], sha(ACC_TOKEN))
        picks = self.e.factory.calls_to("/claude-accounts/pick", "POST")
        self.assertEqual(len(picks), 1)
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))
        self.assertFalse(any(SECRET_PROMPT in m for m in self.e.messages(job_id)))
        self.assertNotIn(ACC_TOKEN, self.e.everything(job_id))

    def test_live_session_two_messages(self):
        self.start([{"lines": [delta("Primera "), delta("respuesta"), result_event("Primera respuesta")]},
                    {"lines": [delta("Segunda"), result_event("Segunda respuesta")]}])
        job_id = self.chat_job()
        self.e.factory.add_live_message(job_id, "uno")
        self.e.factory.add_live_message(job_id, "dos")
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        self.assertEqual(job["result"], {"sessionEnded": True})
        live = self.e.factory.live[job_id]
        self.assertEqual([r["text"] for r in live["replies"]], ["Primera respuesta", "Segunda respuesta"])
        self.assertEqual("".join(live["chunks"]), "Primera respuestaSegunda")
        self.assertTrue(live["closed"])
        self.assertEqual(len(self.probes()), 2)
        self.assertTrue(all("--include-partial-messages" in p["argv"] for p in self.probes()))
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))

    def test_cancel_mid_reply(self):
        self.start([{"lines": [delta("parcial")], "sleep": 30}])
        job_id = self.chat_job()
        self.e.factory.add_live_message(job_id, "uno")
        self.e.wait(lambda: os.path.exists(os.path.join(self.e.bin, "probes.jsonl")), "Claude lanzado")
        self.e.factory.request_cancel(job_id)
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(self.e.factory.live[job_id]["replies"], [])
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))

    def test_internet_enabled_adds_web_tools_and_sources(self):
        text = "Ver [Docs](https://example.com/docs) para más."
        self.start([{"lines": [tool_use("WebSearch", query="docs"), delta(text), result_event(text)]}])
        job_id = self.chat_job()
        self.e.factory.add_live_message(job_id, "busca", allow_internet=True)
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        argv = self.probes()[0]["argv"]
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertIn("WebSearch", allowed)
        self.assertIn("WebFetch", allowed)
        (reply,) = self.e.factory.live[job_id]["replies"]
        self.assertIn("https://example.com/docs", json.dumps(reply))
        self.assertTrue(self.e.factory.live[job_id]["events"])

    def test_no_account_fails_and_launches_nothing(self):
        self.start([{"lines": [result_event("x")]}])
        self.e.factory.accounts.clear()
        job_id = self.chat_job(live=False)
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("sin cuenta de Claude disponible", job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(self.e.bin, "probes.jsonl")))


if __name__ == "__main__":
    unittest.main()
