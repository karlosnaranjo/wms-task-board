"""Prueba de punta a punta del agente: `agent.__main__.main` en un hilo contra el Factory falso, con procesos reales.

Cada escenario arranca la entrada real del agente (configuración JSON, candado, chequeos de arranque, registro de colas,
`Worker`) y comprueba estados finales y llamadas. Todo lo compartido se aísla: carpeta de cupos pesados temporal
(`QUEUE_HEAVY_DIR`), `PATH` con un `claude` simulado y `HANDLERS` restaurado al terminar.
Las esperas son por condición con tope (`factory.wait_for`); no hay `sleep` fijo.
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

from agent import procs
from agent.__main__ import EXIT_OK, main
from agent.tests.fake_factory import FakeFactory
from agent.tests.test_queues import RUNNER
from agent.tests.test_skill_accounts import FAKE_CLAUDE, rate_event, sha
from agent.tests.test_startup import alive, spawn_group
from agent.worker import HANDLERS

PY = sys.executable
AGENT_TOKEN = "fag_SENTINEL-AGENT-TOKEN-e2e-41c8"
ACC_TOKEN = "SENTINEL-ACCOUNT-TOKEN-e2e-77d2"
ACC_DIR = "/tmp/claude-e2e-acc-1"
FEATURES = ["accounts", "max-parallel", "status"]
HEAVY = "heavy_job"
WORKER_KWARGS = dict(heartbeat_seconds=0.2, log_flush_seconds=0.1, kill_after=1.0, lock_notice_seconds=0.2)
DONE = ("succeeded", "failed", "cancelled")


def py(code):
    return [PY, "-c", code]


class E2E:
    """Factory falso + agente (`main` en un hilo) + entorno aislado."""

    def __init__(self, test, max_concurrent=3, heavy_slots=2, orphan=None, with_claude=False, claude_scenario=None):
        self.test = test
        self.tmp = tempfile.mkdtemp(prefix="e2e-test-")
        test.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.project = os.path.join(self.tmp, "proj")
        self.state = os.path.join(self.tmp, "state")
        self.heavy_dir = os.path.join(self.tmp, "heavy")
        self.bin = os.path.join(self.tmp, "bin")
        self.ssh = os.path.join(self.tmp, "ssh")
        for path in (self.project, self.bin, self.ssh):
            os.makedirs(path)
        self.qdir = os.path.join(self.project, "tasks", "_queues")
        self.factory = FakeFactory(token=AGENT_TOKEN).start()
        test.addCleanup(self.factory.stop)
        self.factory.accounts[0].update(token=ACC_TOKEN, configDir=ACC_DIR)

        saved_handlers = dict(HANDLERS)  # main registra las colas en el HANDLERS global: se restaura
        test.addCleanup(lambda: (HANDLERS.clear(), HANDLERS.update(saved_handlers)))
        path = self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")
        patcher = mock.patch.dict(os.environ, {"QUEUE_HEAVY_DIR": self.heavy_dir, "PATH": path})
        patcher.start()
        test.addCleanup(patcher.stop)
        os.environ.pop("QUEUE_HEAVY_SLOTS", None)  # patch.dict restaura el entorno completo al terminar
        if with_claude:
            claude = os.path.join(self.bin, "claude")
            with open(claude, "w", encoding="utf-8") as fh:
                fh.write(FAKE_CLAUDE % {"python": PY})
            os.chmod(claude, os.stat(claude).st_mode | stat.S_IXUSR)
            with open(os.path.join(self.bin, "scenario.json"), "w", encoding="utf-8") as fh:
                json.dump(claude_scenario or {}, fh)

        self.config_path = os.path.join(self.tmp, "agent.json")
        with open(self.config_path, "w", encoding="utf-8") as fh:
            json.dump({"factoryUrl": self.factory.url, "pollSeconds": 0.05, "maxConcurrent": max_concurrent,
                       "stateDir": self.state, "heavySlots": heavy_slots, "heavyProcessCodes": [HEAVY],
                       "workspaces": {"proj-1": {"path": self.project, "runnerFeatures": FEATURES}}}, fh)
        self.stop_event = threading.Event()
        self.exit_code = None
        self.thread = None
        self.orphan = orphan

    def start(self):
        def target():
            self.exit_code = main(["--config", self.config_path], env={"FACTORY_AGENT_TOKEN": AGENT_TOKEN},
                                  stop_event=self.stop_event, install_signals=False, ssh_dir=self.ssh,
                                  limit_mode="rlimit", worker_kwargs=WORKER_KWARGS, orphan_term_wait=3)

        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()
        self.test.addCleanup(self.stop)
        return self

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=30)
            self.test.assertFalse(self.thread.is_alive(), "el agente no se detuvo")
            self.thread = None
            self.test.assertEqual(self.exit_code, EXIT_OK)

    # -- trabajos -----------------------------------------------------------
    def process_job(self, argv, code="plain"):
        return self.factory.add_job("run_process", {"processCode": code}, project_id="proj-1",
                                    process={"argv": argv, "workdir": None})

    def queue_job(self, fake, name="FAC", cards=("FAC-01",)):
        queue_json = {"name": name, "cards": [{"number": k, "id": i, "repos": ["back"], "depends": []}
                                               for i, k in enumerate(cards, 1)]}
        queue_json.update(fake)
        command = {"kind": "script", "value": f"{PY} {RUNNER} --queue {{queue}}", "workdir": None}
        return self.factory.add_job("run_queue", {}, project_id="proj-1", queue_run={
            "queueId": "q-1", "name": name, "parallel": 2, "queueJson": queue_json, "command": command})

    def control(self, command, queue_id="q-1"):
        return self.factory.add_job("control_queue", {"queueId": queue_id, "command": command}, project_id="proj-1")

    def wait(self, predicate, what, timeout=15.0):
        self.test.assertTrue(self.factory.wait_for(predicate, timeout), f"no ocurrió a tiempo: {what}")

    def done(self, job_id, timeout=20.0):
        self.test.assertTrue(self.factory.wait_status(job_id, DONE, timeout),
                             f"trabajo sin cerrar: {self.factory.job(job_id)}")
        return self.factory.job(job_id)

    def messages(self, job_id):
        return [x["message"] for x in self.factory.logs(job_id)]

    def wait_message(self, job_id, text, timeout=15.0):
        self.wait(lambda: any(text in m for m in self.messages(job_id)), f"registro {text!r}", timeout)

    def reports(self, job_id):
        return [c["body"] for c in self.factory.calls_to("/queue-status", "POST") if f"/{job_id}/" in c["path"]]

    def gate(self, name):
        with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as fh:
            fh.write("go")

    def read_control(self, name="FAC"):
        with open(os.path.join(self.qdir, f"{name}.control.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def everything(self, *job_ids):
        """Todo lo observable: archivos (proyecto, estado, cupos), registros y cierres enviados, cuerpos de llamadas."""
        chunks = []
        for root_dir in (self.project, self.state, self.heavy_dir, self.ssh):
            for root, _dirs, files in os.walk(root_dir):
                for name in files:
                    with open(os.path.join(root, name), "rb") as fh:
                        chunks.append(fh.read().decode("utf-8", "replace"))
        for job_id in job_ids:
            chunks += self.messages(job_id)
            chunks.append(json.dumps(self.factory.job(job_id)))
        chunks.append(json.dumps([{"method": c["method"], "path": c["path"], "body": c["body"]}
                                  for c in self.factory.calls]))
        return "\n".join(chunks)


class EndToEndTest(unittest.TestCase):
    def test_run_process_prints_result_line(self):
        e = E2E(self).start()
        job_id = e.process_job(py("print('trabajando'); print('RESULTADO: OK')"))
        job = e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        self.assertEqual(job["result"]["resultLine"], "RESULTADO: OK")
        self.assertIn("trabajando", job["result"]["detail"])
        self.assertEqual(e.factory.status_calls(job_id)[0], {"status": "running"})
        self.assertEqual(e.factory.status_calls(job_id)[-1]["status"], "succeeded")
        self.assertEqual(e.messages(job_id)[-1], "RESULTADO: OK")
        self.assertEqual(procs.list_records(e.state), [])
        self.assertTrue(os.path.exists(os.path.join(e.state, "agent.lock")))

    def test_queue_with_control_order_served_while_running(self):
        e = E2E(self).start()
        card = {"key": "FAC-01", "status": "running"}
        run_id = e.queue_job({
            "print": ["FAC-01 arrancó", "sin tarjeta", "FAC-01: hecho"], "echo_token": True,
            "steps": [{"status": {"state": "running", "cards": [card]}, "gate": True},
                      {"status": {"state": "done", "cards": [dict(card, status="done")]}}]})
        e.wait(lambda: any(r["status"]["state"] == "running" and r["pidAlive"] for r in e.reports(run_id)),
               "reporte de la cola con pidAlive")
        self.assertEqual(e.factory.job(run_id)["status"], "running")

        # órdenes atendidas MIENTRAS la cola corre: seq creciente en control.json
        for expected, command in enumerate(("pause", "resume"), 1):
            ctl = e.done(e.control(command))
            self.assertEqual(ctl["status"], "succeeded", ctl)
            self.assertEqual(ctl["result"], {"seq": expected, "command": command})
            self.assertEqual(e.read_control(), {"seq": expected, "command": command})
            self.assertEqual(e.factory.job(run_id)["status"], "running")
        with open(os.path.join(e.qdir, "FAC.probe.json"), encoding="utf-8") as fh:
            probe = json.load(fh)
        self.assertTrue(alive(probe["pid"]))

        with open(os.path.join(e.qdir, "FAC.gate-0"), "w", encoding="utf-8") as fh:
            fh.write("go")
        job = e.done(run_id)
        self.assertEqual(job["status"], "succeeded", job)
        reports = e.reports(run_id)
        self.assertTrue(all(r["pid"] == probe["pid"] for r in reports))
        self.assertTrue(any(r["pidAlive"] is True and r["status"]["state"] == "running" for r in reports))
        self.assertEqual(reports[-1]["status"]["state"], "done")
        self.assertIs(reports[-1]["pidAlive"], False)
        self.assertFalse(alive(probe["pid"]))
        messages = e.messages(run_id)
        self.assertIn("[FAC-01] FAC-01 arrancó", messages)
        self.assertIn("sin tarjeta", messages)
        self.assertIn("[FAC-01] FAC-01: hecho", messages)
        self.assertEqual(procs.list_records(e.state), [])
        # el token de la cuenta llegó al ejecutor (por su variable) pero nunca a un registro ni a un archivo
        self.assertEqual(probe["env_hashes"], {"FACTORY_ACC_1": sha(ACC_TOKEN)})
        self.assertNotIn(ACC_TOKEN, "\n".join(messages))
        self.assertIn("token=***", messages)
        self.assertNotIn(ACC_TOKEN, e.everything(run_id))

    def test_job_cancelled_midway_kills_the_process_group(self):
        e = E2E(self).start()
        code = ("import subprocess, sys, time\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                "import os; print('pids', os.getpid(), c.pid, flush=True)\n"
                "time.sleep(120)\n")
        job_id = e.process_job(py(code))
        e.wait_message(job_id, "pids ")
        line = next(m for m in e.messages(job_id) if m.startswith("pids "))
        leader, child = (int(x) for x in line.split()[1:])
        self.assertTrue(alive(leader) and alive(child))
        self.assertEqual(len(procs.list_records(e.state)), 1)
        e.factory.request_cancel(job_id)
        job = e.done(job_id)
        self.assertEqual(job["status"], "cancelled", job)
        e.wait(lambda: not alive(leader) and not alive(child), "grupo de procesos muerto")
        self.assertEqual(procs.list_records(e.state), [])
        self.assertNotIn("succeeded", [c["status"] for c in e.factory.status_calls(job_id)])

    def test_skill_process_uses_account_and_reports_usage(self):
        e = E2E(self, with_claude=True, claude_scenario={
            "echo_token": True, "lines": [rate_event(five=0.42, seven=0.1), "RESULTADO: OK"]}).start()
        job_id = e.process_job(["claude", "-p", "/analyze", "--model", "sonnet"], code="analyze-card")
        job = e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job.get("errorMessage"))
        with open(os.path.join(e.bin, "probe.json"), encoding="utf-8") as fh:
            probe = json.load(fh)
        self.assertEqual(probe["token_sha"], sha(ACC_TOKEN))
        self.assertEqual(probe["config_dir"], ACC_DIR)
        picks = e.factory.calls_to("/claude-accounts/pick", "POST")
        self.assertEqual([p["body"].get("purpose") for p in picks], ["analyze-card"])
        self.assertEqual(len(e.factory.usage_reports), 1)
        report = e.factory.usage_reports[0]
        self.assertEqual((report["accountId"], report["fiveHour"], report["sevenDay"]), ("acc-1", 0.42, 0.1))
        self.assertIn("token recibido: ***", e.messages(job_id))
        self.assertNotIn(ACC_TOKEN, e.everything(job_id))
        self.assertEqual(e.factory.limit_hits, [])

    def test_two_heavy_processes_of_one_project_never_overlap(self):
        e = E2E(self, heavy_slots=2).start()  # dos cupos libres: solo el candado por proyecto los serializa
        log_path = os.path.join(e.tmp, "heavy.log")
        gate = os.path.join(e.tmp, "go")
        code = ("import os, sys, time\n"
                f"log, gate, name = {log_path!r}, {gate!r}, sys.argv[1]\n"
                "def note(t):\n"
                "    with open(log, 'a') as fh:\n"
                "        fh.write(t + ' ' + name + '\\n')\n"
                "note('start')\n"
                "end = time.monotonic() + 15\n"
                "while not os.path.exists(gate) and time.monotonic() < end:\n"
                "    time.sleep(0.01)\n"
                "note('end')\n"
                "print('RESULTADO: OK')\n")
        first = e.process_job(py(code) + ["a"], code=HEAVY)
        second = e.process_job(py(code) + ["b"], code=HEAVY)
        # uno corre (espera la puerta) y el otro avisa que espera su turno
        e.wait(lambda: any("esperando cupo" in m for j in (first, second) for m in e.messages(j)),
               "un trabajo esperando el candado del proyecto")
        e.wait(lambda: os.path.exists(log_path), "el primer proceso arrancó")
        with open(log_path, encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().split("\n")) - 1, 1, "el segundo arrancó con el primero en marcha")
        e.gate("go")
        for job_id in (first, second):
            self.assertEqual(e.done(job_id)["status"], "succeeded")
        with open(log_path, encoding="utf-8") as fh:
            lines = [line.split() for line in fh.read().splitlines()]
        events, names = [x[0] for x in lines], [x[1] for x in lines]
        self.assertEqual(events, ["start", "end", "start", "end"])
        self.assertEqual(names[0], names[1])
        self.assertEqual(names[2], names[3])
        self.assertNotEqual(names[0], names[2])
        # los cupos y el candado quedaron en las carpetas temporales, no en ~/.cache/queue_guard
        self.assertTrue(os.path.isdir(e.heavy_dir))
        self.assertTrue(os.path.isdir(os.path.join(e.state, "locks")))

    def test_restart_kills_orphan_before_accepting_jobs(self):
        e = E2E(self)
        orphan, grandchild = spawn_group()
        self.addCleanup(lambda: [self._kill(p) for p in (orphan.pid, grandchild)])
        procs.register(e.state, "job-de-antes", orphan.pid)  # lo dejó el agente anterior
        self.assertTrue(alive(orphan.pid))
        # el trabajo ya está esperando; su salida dice lo que el huérfano era al reclamarlo
        probe = f"import os\nfor p in ({orphan.pid}, {grandchild}):\n"
        probe += "    try:\n        os.kill(p, 0); print('vive', p)\n"
        probe += "    except ProcessLookupError:\n        print('muerto', p)\n"
        job_id = e.process_job(py(probe))
        e.start()
        job = e.done(job_id)
        self.assertEqual(job["status"], "succeeded", job)
        self.assertEqual(e.messages(job_id), [f"muerto {orphan.pid}", f"muerto {grandchild}"])
        self.assertEqual(procs.list_records(e.state), [])
        self.assertFalse(alive(orphan.pid))

    @staticmethod
    def _kill(pid):
        try:
            os.killpg(pid, 9)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, 9)
            except (ProcessLookupError, PermissionError):
                pass

    def test_sentinel_tokens_absent_everywhere(self):
        e = E2E(self, with_claude=True, claude_scenario={"echo_token": True, "lines": ["RESULTADO: OK"]}).start()
        leaks = py("import os\n"
                   f"print('literal', {AGENT_TOKEN!r})\n"
                   "print('env', os.environ.get('FACTORY_AGENT_TOKEN'), os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'))\n")
        script_id = e.process_job(leaks)
        skill_id = e.process_job(["claude", "-p", "/analyze"], code="analyze-card")
        queue_id = e.queue_job({"echo_token": True, "print": ["FAC-01 listo"]})
        ids = (script_id, skill_id, queue_id)
        for job_id in ids:
            self.assertEqual(e.done(job_id)["status"], "succeeded", e.factory.job(job_id))
        self.assertIn("literal ***", e.messages(script_id))
        self.assertIn("env None None", e.messages(script_id))  # el proceso no hereda el entorno del agente
        text = e.everything(*ids)
        for secret in (AGENT_TOKEN, ACC_TOKEN):
            self.assertNotIn(secret, text)
        self.assertIn("token recibido: ***", e.messages(skill_id))
        self.assertIn("token=***", e.messages(queue_id))
        self.assertTrue(e.factory.calls_to("/agent/jobs", "POST"))  # el agente sí habló con Factory (con su cabecera)


if __name__ == "__main__":
    unittest.main()
