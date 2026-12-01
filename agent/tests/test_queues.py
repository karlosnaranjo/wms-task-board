"""Pruebas de agent/queues.py: Factory falso + agente real + «ejecutor» falso (fake_queue_runner.py) como proceso."""
import dataclasses
import json
import os
import sys
import time
import unittest
from unittest import mock

from agent import procs, queues
from agent.config import Workspace
from agent.tests.fake_factory import FakeFactory
from agent.tests.test_worker import Harness, alive
from agent.worker import HANDLERS

PY = sys.executable
RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_queue_runner.py")
ALL_FEATURES = ("accounts", "max-parallel", "status")
TOKEN1 = "SENTINEL-ACC-TOKEN-one-77aa"
TOKEN2 = "SENTINEL-ACC-TOKEN-two-88bb"


def accounts_list(*tokens):
    return [{"id": f"acc-{i}", "name": f"Cuenta {i}", "configDir": f"/tmp/claude-acc-{i}", "token": tok,
             "fiveHourUsed": 0.1, "sevenDayUsed": 0.1, "usageResetsAt": None} for i, tok in enumerate(tokens, 1)]


def sha(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


class QueueHarness(Harness):
    def __init__(self, test, features=ALL_FEATURES, **kw):
        handlers = queues.register(dict(HANDLERS))  # copia: no se toca el HANDLERS global
        super().__init__(test, handlers=handlers, **kw)
        self.worker.config = dataclasses.replace(
            self.config, workspaces={"proj-1": Workspace(path=self.project, runner_features=tuple(features))})
        self.qdir = os.path.join(self.project, "tasks", "_queues")

    def queue_job(self, fake=None, cards=("FAC-01",), name="FAC", command="default", parallel=2, **extra_run):
        queue_json = {"name": name, "cards": [{"number": k, "id": i, "repos": ["back"], "depends": []}
                                               for i, k in enumerate(cards, 1)]}
        queue_json.update(fake or {})
        if command == "default":
            command = {"kind": "script", "value": f"{PY} {RUNNER} --queue {{queue}}", "workdir": None}
        run = {"queueId": "q-1", "name": name, "parallel": parallel, "queueJson": queue_json, "command": command}
        run.update(extra_run)
        return self.factory.add_job("run_queue", {}, project_id="proj-1", queue_run=run)

    def open_gate(self, index, name="FAC"):
        """Libera el paso `index` del ejecutor falso (los pasos con `gate` esperan este archivo)."""
        with open(os.path.join(self.qdir, f"{name}.gate-{index}"), "w", encoding="utf-8") as fh:
            fh.write("go")

    def wait_until(self, test, predicate, what, timeout=10.0):
        test.assertTrue(self.factory.wait_for(predicate, timeout), f"no ocurrió a tiempo: {what}")

    def probe(self, name="FAC"):
        with open(os.path.join(self.qdir, f"{name}.probe.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def reports(self, job_id):
        return [c["body"] for c in self.factory.calls_to("/queue-status", "POST") if f"/{job_id}/" in c["path"]]

    def all_text_files(self):
        found = []
        for root_dir in (self.project, self.state):
            for root, _dirs, files in os.walk(root_dir):
                for name in files:
                    path = os.path.join(root, name)
                    with open(path, "rb") as fh:
                        found.append((path, fh.read().decode("utf-8", "replace")))
        return found


class RunQueueTest(unittest.TestCase):
    def test_full_queue_with_status_reports(self):
        h = QueueHarness(self).start()
        card = {"key": "FAC-01", "status": "running"}
        job_id = h.queue_job({
            "print": ["FAC-01 arrancó", "FAC-010 otra tarjeta", "sin tarjeta", "FAC-01: hecho"],
            "steps": [{"status": {"state": "running", "cards": [card]}, "gate": True},
                      {"status": {"state": "done", "cards": [dict(card, status="done")]}}]})
        h.wait_until(self, lambda: any(r["status"]["state"] == "running" and r["status"]["cards"]
                                       for r in h.reports(job_id)), "reporte running con tarjetas")
        h.open_gate(0)
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        # cola escrita y comando con las opciones declaradas
        with open(os.path.join(h.qdir, "FAC.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["cards"][0]["number"], "FAC-01")
        probe = h.probe()
        self.assertEqual(probe["argv"][:2], ["--queue", "tasks/_queues/FAC.json"])
        self.assertIn("--max-parallel", probe["argv"])
        self.assertEqual(probe["argv"][probe["argv"].index("--max-parallel") + 1], "2")
        self.assertIn("--accounts", probe["argv"])
        self.assertEqual(os.path.realpath(probe["cwd"]), os.path.realpath(h.project))
        # estado: pid del ejecutor, pidAlive y estado final
        reports = h.reports(job_id)
        self.assertGreaterEqual(len(reports), 2)
        running = [r for r in reports if r["status"]["state"] == "running"]
        self.assertTrue(running)
        self.assertTrue(all(r["pid"] == probe["pid"] and r["pidAlive"] is True for r in running[:1]))
        self.assertTrue(any(r["pidAlive"] is True and r["status"]["cards"] for r in running))
        self.assertEqual(reports[-1]["status"]["state"], "done")
        self.assertIs(reports[-1]["pidAlive"], False)
        self.assertEqual(reports[-1]["pid"], probe["pid"])
        self.assertFalse(alive(probe["pid"]))
        # registros con prefijo de tarjeta solo cuando empieza con su clave
        messages = h.messages(job_id)
        self.assertIn("[FAC-01] FAC-01 arrancó", messages)
        self.assertIn("FAC-010 otra tarjeta", messages)
        self.assertIn("sin tarjeta", messages)
        self.assertIn("[FAC-01] FAC-01: hecho", messages)
        # el registro del proceso se borra
        self.assertEqual(procs.list_records(h.state), [])

    def test_status_with_outcomes_is_forwarded_intact(self):
        h = QueueHarness(self).start()
        stages = [{"name": "develop", "status": "done", "outcome": "ok", "notes": "1 tarjeta"},
                  {"name": "qa", "status": "done", "outcome": "bloqueada", "notes": "IA bloqueada"}]
        cards = [{"key": "FAC-01", "status": "done",
                  "stages": {"develop": {"outcome": "ok", "notes": ""}, "qa": {"outcome": "bloqueada", "notes": "x"}}}]
        summary = {"cards_total": 1, "cards_complete": 0, "result": "incompleta"}
        final = {"state": "done", "stages": stages, "cards": cards, "summary": summary}
        job_id = h.queue_job({"steps": [{"status": final}], "linger": 0.3})
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        reports = [r for r in h.reports(job_id) if r["status"].get("summary")]
        self.assertTrue(reports, "ningún reporte con summary")
        body = reports[-1]["status"]
        self.assertEqual(body["stages"], stages)
        self.assertEqual(body["stages"][1]["outcome"], "bloqueada")
        self.assertEqual(body["cards"], cards)
        self.assertEqual(body["cards"][0]["stages"]["qa"], {"outcome": "bloqueada", "notes": "x"})
        self.assertEqual(body["summary"], summary)
        self.assertEqual(body["schema"], 1)
        # idéntico al status escrito por el ejecutor, salvo `pid` (y el heartbeat que el propio ejecutor puso)
        with open(os.path.join(h.qdir, "FAC.status.json"), encoding="utf-8") as fh:
            written = json.load(fh)
        self.assertEqual({k: v for k, v in body.items() if k != "pid"}, {k: v for k, v in written.items() if k != "pid"})

    def test_old_status_without_outcome_or_summary_is_forwarded(self):
        h = QueueHarness(self).start()
        card = {"key": "FAC-01", "status": "done"}
        old = {"state": "done", "stages": [{"name": "develop", "status": "done"}], "cards": [card]}
        job_id = h.queue_job({"steps": [{"status": old}], "linger": 0.3})
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        reports = h.reports(job_id)
        self.assertTrue(reports)
        body = reports[-1]["status"]
        self.assertEqual(body["state"], "done")
        self.assertEqual(body["schema"], 1)
        self.assertEqual(body["stages"], [{"name": "develop", "status": "done"}])
        self.assertEqual(body["cards"], [card])
        self.assertNotIn("summary", body)
        self.assertNotIn("outcome", body["stages"][0])

    def test_accounts_enumerated_file_without_tokens_and_deleted(self):
        h = QueueHarness(self).start()
        h.factory.accounts = accounts_list(TOKEN1, TOKEN2)
        job_id = h.queue_job({"echo_token": True, "linger": 0.3})
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        bodies = [c["body"] for c in h.factory.calls_to("/claude-accounts/pick", "POST")]
        self.assertEqual([b.get("excludeIds") for b in bodies], [None, ["acc-1"], ["acc-1", "acc-2"]])
        self.assertTrue(all(b["purpose"] == "queue" for b in bodies))
        probe = h.probe()
        acc_file = probe["accounts_file"]
        self.assertEqual(acc_file["mode"], "0o600")
        entries = json.loads(acc_file["text"])
        self.assertEqual([e["key"] for e in entries], ["acc-1", "acc-2"])
        self.assertEqual([e["token_env"] for e in entries], ["FACTORY_ACC_1", "FACTORY_ACC_2"])
        self.assertEqual([e["position"] for e in entries], [0, 1])
        self.assertTrue(all(e["active"] is True for e in entries))
        self.assertEqual(entries[0]["config_dir"], "/tmp/claude-acc-1")
        self.assertNotIn("token", acc_file["text"].replace("token_env", ""))
        # los tokens viajan solo por el entorno del proceso de la cola, y no se hereda CLAUDE_*
        self.assertEqual(probe["env_hashes"], {"FACTORY_ACC_1": sha(TOKEN1), "FACTORY_ACC_2": sha(TOKEN2)})
        self.assertEqual(probe["claude_env"], [])
        # archivo temporal borrado al terminar
        self.assertFalse(os.path.exists(acc_file["path"]))
        self.assertEqual(os.listdir(os.path.join(h.state, "accounts")), [])
        # centinelas ausentes de archivos, cuerpos enviados y registro (la salida imprimió el token)
        self.assert_no_tokens(h, job_id, (TOKEN1, TOKEN2))
        self.assertTrue(any("token=***" in m for m in h.messages(job_id)))

    def assert_no_tokens(self, h, job_id, tokens):
        for path, text in h.all_text_files():
            for token in tokens:
                self.assertNotIn(token, text, path)
        sent = json.dumps([c["body"] for c in h.factory.calls if c["body"] is not None])
        logs = json.dumps(h.factory.logs(job_id))
        for token in tokens:
            self.assertNotIn(token, sent)
            self.assertNotIn(token, logs)

    def test_no_available_accounts_fails_with_reason(self):
        h = QueueHarness(self).start()
        h.factory.accounts = []
        job = h.done(h.queue_job())
        self.assertEqual(job["status"], "failed")
        self.assertIn("none_active", job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(h.qdir, "FAC.probe.json")))

    def test_project_without_status_nor_accounts_uses_synthetic_status(self):
        h = QueueHarness(self, features=()).start()
        job_id = h.queue_job({"linger": 1.0})
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        probe = h.probe()
        self.assertEqual(probe["argv"], ["--queue", "tasks/_queues/FAC.json"])  # sin --max-parallel ni --accounts
        self.assertEqual(h.factory.calls_to("/claude-accounts/pick"), [])
        self.assertTrue(any("sesión de Claude por defecto" in m for m in h.messages(job_id)))
        reports = h.reports(job_id)
        self.assertGreaterEqual(len(reports), 2)
        first, last = reports[0], reports[-1]
        self.assertEqual(first["status"]["schema"], 1)
        self.assertEqual(first["status"]["state"], "running")
        self.assertEqual(first["status"]["cards"], [])
        self.assertEqual(first["pid"], probe["pid"])
        self.assertTrue(any(r["pidAlive"] is True for r in reports))
        self.assertEqual(last["status"]["state"], "done")
        self.assertIs(last["pidAlive"], False)

    def test_synthetic_status_ends_failed_on_exit_code(self):
        h = QueueHarness(self, features=()).start()
        job_id = h.queue_job({"exit": 3, "linger": 0.3})
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("código 3", job["errorMessage"])
        self.assertEqual(h.reports(job_id)[-1]["status"]["state"], "failed")

    def test_max_parallel_only_when_declared(self):
        h = QueueHarness(self, features=("accounts",)).start()
        job_id = h.queue_job()
        h.done(job_id)
        argv = h.probe()["argv"]
        self.assertNotIn("--max-parallel", argv)
        self.assertIn("--accounts", argv)
        # sin `status` el estado se sintetiza aunque haya cuentas
        self.assertEqual(h.reports(job_id)[0]["status"]["cards"], [])

    def test_rejected_commands(self):
        h = QueueHarness(self).start()
        cases = [
            ({"kind": "skill", "value": "kanban"}, "tipo 'skill'"),
            (None, "proceso maestro"),
            ({"kind": "script", "value": f"{PY} {RUNNER} {{otro}}"}, "marcador no admitido"),
            ({"kind": "script", "value": "  "}, "vacío"),
        ]
        for command, fragment in cases:
            with self.subTest(command=command):
                job = h.done(h.queue_job(command=command))
                self.assertEqual(job["status"], "failed")
                self.assertIn(fragment, job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(h.qdir, "FAC.probe.json")))
        self.assertEqual(h.factory.calls_to("/claude-accounts/pick"), [])

    def test_invalid_queue_name_and_workdir(self):
        h = QueueHarness(self).start()
        for name in ("../evil", "a b", "-x", ""):
            with self.subTest(name=name):
                job = h.done(h.queue_job(name=name))
                self.assertEqual(job["status"], "failed")
                self.assertIn("nombre de cola inválido", job["errorMessage"])
        bad = {"kind": "script", "value": f"{PY} {RUNNER} --queue {{queue}}", "workdir": "../fuera"}
        job = h.done(h.queue_job(command=bad))
        self.assertEqual(job["status"], "failed")
        self.assertIn("carpeta de trabajo inválida", job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(h.project), "evil.json")))

    def test_workdir_is_respected_and_queue_path_is_relative_to_it(self):
        h = QueueHarness(self).start()
        os.makedirs(os.path.join(h.project, "sub"))
        command = {"kind": "script", "value": f"{PY} {RUNNER} --queue {{queue}}", "workdir": "sub"}
        job = h.done(h.queue_job(command=command))
        self.assertEqual(job["status"], "succeeded", job)
        probe = h.probe()
        self.assertEqual(os.path.realpath(probe["cwd"]), os.path.realpath(os.path.join(h.project, "sub")))
        self.assertEqual(probe["argv"][1], "../tasks/_queues/FAC.json")

    def test_usage_forwarded_once_per_change(self):
        h = QueueHarness(self).start()
        usage = {"account": "acc-1", "five_hour": 0.4, "seven_day": 0.1, "resets_at": "2030-01-01T00:00:00Z"}
        job_id = h.queue_job({"steps": [{"status": {"usage": usage}, "gate": True},
                                        {"status": {"state": "done", "usage": dict(usage, five_hour=0.5)}}]})
        h.wait_until(self, lambda: len(h.factory.usage_reports) >= 1, "reporte de uso 0.4")
        h.open_gate(0)
        h.done(job_id)
        reports = h.factory.usage_reports
        self.assertEqual([(r["accountId"], r["fiveHour"]) for r in reports], [("acc-1", 0.4), ("acc-1", 0.5)])
        self.assertEqual(reports[0]["sevenDay"], 0.1)
        self.assertEqual(reports[0]["resetsAt"], "2030-01-01T00:00:00Z")

    def test_limit_hit_once_per_quota_pause(self):
        h = QueueHarness(self).start()
        usage = {"account": "acc-1", "five_hour": 0.95, "seven_day": 0.2, "resets_at": "2030-01-01T05:00:00Z"}
        paused = {"state": "paused", "usage": usage, "attention": [{"kind": "quota", "card": None, "msg": "cuota"}]}
        running = {"state": "running", "usage": usage}
        steps = [{"status": paused, "gate": True}, {"status": running, "gate": True}, {"status": paused, "gate": True},
                 {"status": {"state": "done", "usage": usage}}]
        job_id = h.queue_job({"steps": steps})

        def count(state):
            return len([r for r in h.reports(job_id) if r["status"]["state"] == state])

        # cada pausa se observa en varios ciclos antes de pasar al paso siguiente (el aviso debe ser uno solo)
        h.wait_until(self, lambda: len(h.factory.limit_hits) == 1 and count("paused") >= 2, "primera pausa vista dos veces")
        h.open_gate(0)
        h.wait_until(self, lambda: count("running") >= 1, "estado running entre las pausas")
        h.open_gate(1)
        h.wait_until(self, lambda: len(h.factory.limit_hits) == 2 and count("paused") >= 4, "segunda pausa vista dos veces")
        h.open_gate(2)
        h.done(job_id)
        hits = h.factory.limit_hits
        self.assertEqual(len(hits), 2, hits)  # una por pausa, aunque cada pausa se vio en varios ciclos
        self.assertTrue(all(x["accountId"] == "acc-1" and x["resetsAt"] == "2030-01-01T05:00:00Z" for x in hits))
        paused_reports = [r for r in h.reports(job_id) if r["status"]["state"] == "paused"]
        self.assertGreater(len(paused_reports), 2)

    def test_missing_or_corrupt_status_skipped(self):
        h = QueueHarness(self).start()
        job_id = h.queue_job({"steps": [{"status": {"state": "running"}, "gate": True},
                                        {"corrupt": True, "gate": True},
                                        {"status": {"state": "done"}}], "linger": 0.0})
        reads = []  # resultado de cada lectura del status.json por el agente
        real_read = queues._read_json

        def spy(path):
            data = real_read(path)
            if str(path).endswith("FAC.status.json"):
                reads.append(data)
            return data

        with mock.patch.object(queues, "_read_json", spy):
            h.wait_until(self, lambda: any(r["status"]["state"] == "running" for r in h.reports(job_id)),
                         "reporte running")
            seen = len(reads)
            h.open_gate(0)  # el ejecutor escribe el JSON corrupto y espera
            # el archivo nunca desaparece (escritura atómica): una lectura nula posterior es la del corrupto
            h.wait_until(self, lambda: None in reads[seen:], "lectura del status.json corrupto")
            h.open_gate(1)
            job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        reports = h.reports(job_id)
        self.assertTrue(reports)
        self.assertTrue(all(r["status"]["state"] in ("running", "done") for r in reports))
        self.assertEqual(reports[-1]["status"]["state"], "done")

    def test_cancel_terminates_the_runner_group(self):
        h = QueueHarness(self).start()
        h.factory.accounts = accounts_list(TOKEN1)
        job_id = h.queue_job({"hang": True, "steps": [{"status": {"state": "running"}}]})
        self.assertTrue(h.factory.wait_for(lambda: h.reports(job_id), 10))
        pid = h.reports(job_id)[0]["pid"]
        self.assertTrue(alive(pid))
        self.assertEqual([r["jobId"] for r in procs.list_records(h.state)], [job_id])
        h.factory.request_cancel(job_id)
        job = h.done(job_id)
        self.assertEqual(job["status"], "cancelled")
        deadline = time.time() + 5
        while alive(pid) and time.time() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(pid))
        self.assertEqual(procs.list_records(h.state), [])
        self.assertEqual(os.listdir(os.path.join(h.state, "accounts")), [])
        last = h.reports(job_id)[-1]
        self.assertIs(last["pidAlive"], False)
        self.assert_no_tokens(h, job_id, (TOKEN1,))

    def test_executor_exit_with_error_fails_the_job(self):
        h = QueueHarness(self).start()
        job_id = h.queue_job({"exit": 2, "steps": [{"status": {"state": "failed"}}]})
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("código 2", job["errorMessage"])
        self.assertIn("failed", job["errorMessage"])


class ControlQueueTest(unittest.TestCase):
    def control(self, h, command, queue_id="q-1", **payload):
        job_id = h.factory.add_job("control_queue", dict({"queueId": queue_id, "command": command}, **payload),
                                   project_id="proj-1")
        return h.done(job_id)

    def read_control(self, h, name="FAC"):
        with open(os.path.join(h.qdir, f"{name}.control.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_control_json_with_increasing_seq(self):
        h = QueueHarness(self).start()
        self.assertEqual(h.done(h.queue_job())["status"], "succeeded")  # deja la cola registrada
        for expected, command in enumerate(("pause", "resume", "cancel"), 1):
            job = self.control(h, command)
            self.assertEqual(job["status"], "succeeded", job)
            self.assertEqual(job["result"], {"seq": expected, "command": command})
            self.assertEqual(self.read_control(h), {"seq": expected, "command": command})
        leftovers = [f for f in os.listdir(h.qdir) if f.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_seq_continues_from_existing_control_file(self):
        h = QueueHarness(self).start()
        h.done(h.queue_job())
        with open(os.path.join(h.qdir, "FAC.control.json"), "w", encoding="utf-8") as fh:
            json.dump({"seq": 41, "command": "pause", "account_order": ["k1"]}, fh)
        self.assertEqual(self.control(h, "resume")["status"], "succeeded")
        self.assertEqual(self.read_control(h), {"seq": 42, "command": "resume"})

    def test_unknown_queue_and_invalid_command_fail(self):
        h = QueueHarness(self).start()
        job = self.control(h, "pause", queue_id="no-existe")
        self.assertEqual(job["status"], "failed")
        self.assertIn("cola desconocida", job["errorMessage"])
        h.done(h.queue_job())
        job = self.control(h, "explotar")
        self.assertEqual(job["status"], "failed")
        self.assertIn("orden de cola inválida", job["errorMessage"])
        self.assertFalse(os.path.exists(os.path.join(h.qdir, "FAC.control.json")))

    def test_control_reaches_a_running_queue(self):
        h = QueueHarness(self).start()
        run_id = h.queue_job({"hang": True, "steps": [{"status": {"state": "running"}}]})
        self.assertTrue(h.factory.wait_for(lambda: h.reports(run_id), 10))
        job = self.control(h, "cancel")
        self.assertEqual(job["status"], "succeeded", job)
        self.assertEqual(self.read_control(h), {"seq": 1, "command": "cancel"})
        h.factory.request_cancel(run_id)
        self.assertEqual(h.done(run_id)["status"], "cancelled")


class RegisterTest(unittest.TestCase):
    def test_register_sets_both_handlers_only_in_the_given_dict(self):
        mine = {}
        queues.register(mine)
        self.assertIs(mine["run_queue"], queues.handle_run_queue)
        self.assertIs(mine["control_queue"], queues.handle_control_queue)
        self.assertIsNot(HANDLERS["run_queue"], queues.handle_run_queue)


if __name__ == "__main__":
    unittest.main()
