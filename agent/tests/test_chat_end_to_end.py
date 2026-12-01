"""Prueba de punta a punta del turno de conversación con la IA: `agent.__main__.main` contra el Factory falso.

Un trabajo `run_process` `analyze_requirement` con `args.conversationId` y proceso nativo (`argv: null`) recorre la
entrada real del agente (reclamo, contexto, descarga de adjuntos, cuenta de Claude, lanzamiento, cierre). El `claude`
es un script falso en el `PATH` que registra con qué archivos y argumentos lo lanzaron; nunca hay red ni `claude` real.
"""
import json
import os
import stat
import unittest

from agent.tests.test_end_to_end import ACC_DIR, ACC_TOKEN, PY, E2E
from agent.tests.test_skill_accounts import sha

PNG = b"\x89PNG\r\n-e2e-imagen"
RESULT = {
    "summary": "Se pide un listado de clientes con filtros.",
    "changes": [{"area": "Listado", "description": "Agregar la columna de ciudad"}],
    "repos": [{"name": "back", "reason": "Entrega los datos"}],
    "questions": [{"text": "¿Quién puede ver el listado?"}],
    "cards": [{"title": "Columna nueva", "description": "Agregar la columna", "repos": ["back"], "kind": "feature", "dependsOn": []}],
}

# `claude` falso: guarda lo que vio al lanzarse (argumentos, cuenta, contenido de los archivos del prompt) y emite el
# escenario como líneas stream-json.
CLAUDE = """#!%(python)s
import hashlib, json, os, re, sys
here = os.path.dirname(os.path.abspath(__file__))
scenario = json.load(open(os.path.join(here, "scenario.json")))
prompt = sys.argv[sys.argv.index("-p") + 1]
token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
files = {}
for path in sorted(set(re.findall(r"/[^\\s]*att-\\d+\\.\\w+", prompt))):
    files[path] = open(path, "rb").read().hex() if os.path.exists(path) else None
probe = {"argv": sys.argv[1:], "cwd": os.getcwd(), "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
         "token_sha": hashlib.sha256(token.encode()).hexdigest() if token else None, "files": files}
json.dump(probe, open(os.path.join(here, "probe.json"), "w"))
for line in scenario["lines"]:
    print(json.dumps(line), flush=True)
"""


def result_event(text):
    return {"type": "result", "subtype": "success", "is_error": False, "result": text}


def context():
    return {
        "requirementId": "req-1", "title": "Listado de clientes", "description": "Quiero ver los clientes por ciudad",
        "attachments": [{"id": "att-img", "name": "pantalla.png", "mimeType": "image/png", "sizeBytes": len(PNG),
                         "kind": "image", "text": None,
                         "description": "Captura del listado actual"}],
        "audios": [{"id": "aud-1", "durationMs": 4000, "transcript": "Que también filtre por fecha"}],
        "project": {"id": "proj-1", "name": "Proyecto"}, "conversationId": "conv-1",
        "repos": [{"name": "back", "technology": "NestJS", "integrationBranch": "develop"}],
        "messages": [{"seq": 1, "role": "user", "content": "Analiza esto", "result": None,
                      "attachmentIds": ["att-img"], "audioIds": ["aud-1"]}],
        "kanban": {"cards": []},
    }


class ChatEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.e = E2E(self)

    def start(self, lines):
        e = self.e
        path = os.path.join(e.bin, "claude")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(CLAUDE % {"python": PY})
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        with open(os.path.join(e.bin, "scenario.json"), "w", encoding="utf-8") as fh:
            json.dump({"lines": lines}, fh)
        return e.start()

    def chat_job(self, model=None):
        e = self.e
        payload = {"processCode": "analyze_requirement", "args": {"conversationId": "conv-1"}}
        if model:
            payload["model"] = model
        job_id = e.factory.add_job("run_process", payload,
                                   project_id="proj-1", process={"argv": None, "kind": "native", "workdir": None})
        e.factory.conversations[job_id] = context()
        e.factory.attachment_bytes[(job_id, "att-img")] = PNG
        return job_id

    def probe(self):
        with open(os.path.join(self.e.bin, "probe.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_chat_turn_reports_structured_result_and_cleans_up(self):
        self.start([{"type": "system", "subtype": "init"}, {"type": "assistant", "message": "analizando"},
                    result_event("```json\n" + json.dumps(RESULT) + "\n```")])
        job_id = self.chat_job()
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        self.assertEqual(job["result"], RESULT)
        self.assertEqual([c["status"] for c in self.e.factory.status_calls(job_id)][-1], "succeeded")

        probe = self.probe()
        self.assertEqual(probe["cwd"], os.path.realpath(self.e.project))
        self.assertEqual(probe["token_sha"], sha(ACC_TOKEN))
        self.assertEqual(probe["config_dir"], ACC_DIR)
        argv = probe["argv"]
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertIn("--allowedTools", argv)
        self.assertEqual(argv[argv.index("--allowedTools") + 1:argv.index("--allowedTools") + 4], ["Read", "Glob", "Grep"])
        self.assertIn("Bash", argv[argv.index("--disallowedTools") + 1:])
        prompt = argv[argv.index("-p") + 1]
        self.assertIn("Que también filtre por fecha", prompt)  # el audio llega solo como transcripción
        self.assertIn("  Descripción: Captura del listado actual", prompt)
        # La imagen ya estaba en disco cuando se lanzó Claude, y es la que sirvió Factory.
        self.assertEqual(list(probe["files"].values()), [PNG.hex()])
        (image_path,) = probe["files"]
        self.assertTrue(image_path.startswith(os.path.join(self.e.state, "chat", job_id)))
        downloads = self.e.factory.calls_to("/content", "GET")
        self.assertEqual(len(downloads), 1)
        self.assertIn("/att-img/content", downloads[0]["path"])
        # La carpeta temporal desapareció al cerrar.
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))
        picks = self.e.factory.calls_to("/claude-accounts/pick", "POST")
        self.assertEqual([p["body"].get("purpose") for p in picks], ["analyze_requirement"])
        self.assertNotIn(ACC_TOKEN, self.e.everything(job_id))

    def _model_of_run(self, payload_model=None, default_model=None):
        if default_model:
            with open(self.e.config_path, encoding="utf-8") as fh:
                cfg = json.load(fh)
            cfg["defaultModel"] = default_model
            with open(self.e.config_path, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh)
        self.start([result_event(json.dumps(RESULT))])
        job_id = self.chat_job(model=payload_model)
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        argv = self.probe()["argv"]
        return argv[argv.index("--model") + 1]

    def test_model_defaults_to_sonnet(self):
        self.assertEqual(self._model_of_run(), "sonnet")

    def test_payload_model_reaches_claude(self):
        self.assertEqual(self._model_of_run(payload_model="otro-modelo"), "otro-modelo")

    def test_config_default_model_reaches_claude(self):
        self.assertEqual(self._model_of_run(default_model="modelo-config"), "modelo-config")

    def test_text_without_json_fails_with_format_message(self):
        self.start([result_event("Claro, entiendo lo que piden pero no sé cómo responderte.")])
        job_id = self.chat_job()
        job = self.e.done(job_id)
        self.assertEqual((job["status"], job["errorMessage"]), ("failed", "la IA no devolvió el formato esperado"))
        self.assertNotIn("succeeded", [c["status"] for c in self.e.factory.status_calls(job_id)])
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))

    def test_no_available_account_fails_with_reason_and_launches_nothing(self):
        self.start([result_event(json.dumps(RESULT))])
        self.e.factory.accounts.clear()
        job_id = self.chat_job()
        job = self.e.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("sin cuenta de Claude disponible: none_active", job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(self.e.bin, "probe.json")))
        self.assertFalse(os.path.exists(os.path.join(self.e.state, "chat", job_id)))


if __name__ == "__main__":
    unittest.main()
