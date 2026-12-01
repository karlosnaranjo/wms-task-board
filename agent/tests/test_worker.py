"""Pruebas de agent/worker.py contra el Factory falso y procesos reales (intervalos reducidos)."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from agent import procs
from agent.api import ApiClient
from agent.config import AgentConfig, Workspace
from agent.logsafe import Redactor
from agent.runner import HeavySlots
from agent.tests.fake_factory import FakeFactory
from agent.worker import HANDLERS, JobFailed, Outcome, Worker

PY = sys.executable
TOKEN = "SENTINEL-TOKEN-9f3a7c"


def py(code):
    return [PY, "-c", code]


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    return True


class Harness:
    """Factory falso + agente (hilo) con configuración temporal."""

    def __init__(self, test, max_concurrent=2, heavy_codes=(), heavy_slots=2, worker_cls=Worker, **worker_kwargs):
        self.test = test
        self.tmp = tempfile.mkdtemp(prefix="worker-test-")
        test.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(self.project)
        self.state = os.path.join(self.tmp, "state")
        self.factory = FakeFactory(token=TOKEN).start()
        test.addCleanup(self.factory.stop)
        self.config = AgentConfig(
            factory_url=self.factory.url, token=TOKEN, poll_seconds=0.05, max_concurrent=max_concurrent,
            workspaces={"proj-1": Workspace(path=self.project)}, state_dir=self.state, heavy_slots=heavy_slots,
            heavy_process_codes=tuple(heavy_codes))
        self.redactor = Redactor()
        self.api = ApiClient(self.factory.url, TOKEN, redactor=self.redactor, retries=0, backoff=0.01, timeout=5)
        kwargs = dict(heartbeat_seconds=0.2, log_flush_seconds=0.1, limit_mode="rlimit", kill_after=1.0,
                      lock_notice_seconds=0.2)
        kwargs.update(worker_kwargs)
        self.worker = worker_cls(self.config, self.api, self.redactor, **kwargs)
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.worker.run_forever, args=(self.stop_event,), daemon=True)
        self.thread.start()
        self.test.addCleanup(self.stop)
        return self

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=20)

    def job(self, argv, **kw):
        return self.factory.add_job("run_process", {"processCode": kw.pop("code", "x")}, project_id="proj-1",
                                    process={"argv": argv, **({"workdir": kw["workdir"]} if "workdir" in kw else {})})

    def done(self, job_id, timeout=15):
        self.test.assertTrue(self.factory.wait_status(job_id, ("succeeded", "failed", "cancelled"), timeout),
                             f"trabajo sin cerrar: {self.factory.job(job_id)['status']}")
        return self.factory.job(job_id)

    def messages(self, job_id):
        return [x["message"] for x in self.factory.logs(job_id)]


class WorkerTest(unittest.TestCase):
    def test_success_with_result_line(self):
        h = Harness(self).start()
        job_id = h.job(py("print('trabajando'); print('RESULTADO: OK')"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded")
        self.assertEqual(job["result"]["resultLine"], "RESULTADO: OK")
        self.assertIn("trabajando", job["result"]["detail"])
        self.assertEqual(h.factory.status_calls(job_id)[0], {"status": "running"})
        self.assertIn("RESULTADO: OK", h.messages(job_id))

    def test_failure_exit_code_1(self):
        h = Harness(self).start()
        job_id = h.job(py("print('algo salió mal'); raise SystemExit(1)"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("código 1", job["errorMessage"])
        self.assertIn("algo salió mal", job["errorMessage"])
        self.assertLessEqual(len(job["errorMessage"]), 2000)

    def test_cancel_requested_mid_run_kills_process(self):
        h = Harness(self).start()
        job_id = h.job(py("import os,time; print(os.getpid(), flush=True); time.sleep(60)"))
        self.assertTrue(h.factory.wait_for(lambda: h.factory.logs(job_id)))
        pid = int(h.messages(job_id)[0])
        self.assertTrue(alive(pid))
        h.factory.request_cancel(job_id)
        job = h.done(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertTrue(h.factory.wait_for(lambda: not alive(pid), 5))
        self.assertEqual(procs.list_records(h.state), [])

    def test_heartbeat_in_long_job(self):
        h = Harness(self).start()
        job_id = h.job(py("import time; time.sleep(1.5)"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded")
        running = [b for b in h.factory.status_calls(job_id) if b["status"] == "running"]
        self.assertGreaterEqual(len(running), 4, running)  # inicio + latidos cada 0.2 s

    def test_log_batches_within_limits(self):
        h = Harness(self).start()
        job_id = h.job(py("print('x' * 5000)\n"
                          "for i in range(450): print('linea', i)\n"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded")
        posts = [c for c in h.factory.calls_to("/logs") if c["method"] == "POST"]
        self.assertTrue(posts)
        for call in posts:
            self.assertEqual(call["status"], 200)
            self.assertTrue(1 <= len(call["body"]["lines"]) <= 200)
        logs = h.factory.logs(job_id)
        self.assertEqual(len(logs), 451)
        self.assertEqual(len(logs[0]["message"]), 4000)
        self.assertEqual(logs[-1]["message"], "linea 449")
        self.assertEqual([x["seq"] for x in logs], list(range(1, 452)))
        self.assertTrue(all(c["status"] == 200 for c in h.factory.calls))

    def test_not_implemented_kinds_fail(self):
        h = Harness(self).start()
        a = h.factory.add_job("run_queue", {})
        b = h.factory.add_job("control_queue", {})
        for job_id in (a, b):
            job = h.done(job_id)
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["errorMessage"], "tipo no implementado")

    def test_unknown_handler_fails_clearly(self):
        h = Harness(self, handlers={}).start()
        job_id = h.job(py("pass"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("desconocido", job["errorMessage"])

    def test_missing_workspace(self):
        h = Harness(self).start()
        job_id = h.factory.add_job("run_process", {"processCode": "x"}, project_id="otro", process={"argv": py("pass")})
        job = h.done(job_id)
        self.assertEqual((job["status"], job["errorMessage"]), ("failed", "workspace no configurado"))

    def test_native_process_not_run(self):
        h = Harness(self).start()
        job_id = h.factory.add_job("run_process", {"processCode": "x"}, process={"argv": None, "kind": "native"})
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["errorMessage"], "proceso nativo no se ejecuta en el agente")

    def test_invalid_workdir_fails(self):
        h = Harness(self).start()
        job = h.done(h.job(py("pass"), workdir="../fuera"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("carpeta de trabajo inválida", job["errorMessage"])

    def test_workdir_is_used(self):
        h = Harness(self).start()
        os.makedirs(os.path.join(h.project, "sub"))
        job_id = h.job(py("import os; print(os.getcwd())"), workdir="sub")
        self.assertEqual(h.done(job_id)["status"], "succeeded")
        self.assertEqual(h.messages(job_id)[0], os.path.realpath(os.path.join(h.project, "sub")))

    def test_two_jobs_at_once_with_max_concurrent_2(self):
        h = Harness(self, max_concurrent=2).start()
        ids = [h.job(py("import time; time.sleep(1.2); print('fin')")) for _ in range(3)]
        self.assertTrue(h.factory.wait_for(lambda: sum(h.factory.job(i)["status"] == "running" for i in ids) == 2, 5))
        time.sleep(0.4)  # el tercero no se reclama mientras haya 2 en marcha
        self.assertEqual(sorted(h.factory.job(i)["status"] for i in ids), ["pending", "running", "running"])
        for i in ids:
            self.assertEqual(h.done(i)["status"], "succeeded")

    def test_ordered_shutdown(self):
        h = Harness(self).start()
        job_id = h.job(py("import os,time; print(os.getpid(), flush=True); time.sleep(60)"))
        self.assertTrue(h.factory.wait_for(lambda: h.factory.logs(job_id)))
        pid = int(h.messages(job_id)[0])
        later = h.factory.add_job("run_process", {"processCode": "x"}, process={"argv": py("pass")})
        h.stop_event.set()
        h.thread.join(timeout=20)
        self.assertFalse(h.thread.is_alive())
        self.assertFalse(alive(pid))
        job = h.factory.job(job_id)
        # El back solo acepta `cancelled` tras una solicitud: sin ella se cierra `failed` «agente detenido».
        self.assertEqual((job["status"], job["errorMessage"]), ("failed", "agente detenido"))
        self.assertEqual([b["status"] for b in h.factory.status_calls(job_id)][-2:], ["cancelled", "failed"])
        self.assertEqual(procs.list_records(h.state), [])
        self.assertIn(h.factory.job(later)["status"], ("pending", "failed", "succeeded"))

    def test_shutdown_after_cancel_request_closes_cancelled(self):
        h = Harness(self, heartbeat_seconds=60).start()
        job_id = h.job(py("import time; print('go', flush=True); time.sleep(60)"))
        self.assertTrue(h.factory.wait_for(lambda: h.factory.logs(job_id)))
        h.factory.request_cancel(job_id)
        h.stop_event.set()
        h.thread.join(timeout=20)
        self.assertEqual(h.factory.job(job_id)["status"], "cancelled")

    def test_process_record_created_and_removed(self):
        h = Harness(self).start()
        job_id = h.job(py("import os,time; print(os.getpid(), flush=True); time.sleep(1)"))
        self.assertTrue(h.factory.wait_for(lambda: procs.list_records(h.state), 5))
        rec = procs.list_records(h.state)[0]
        self.assertEqual(rec["jobId"], job_id)
        self.assertEqual(rec["pgid"], int(h.messages(job_id)[0]) if h.factory.logs(job_id) else rec["pgid"])
        self.assertIsInstance(rec["starttime"], int)
        self.assertEqual(h.done(job_id)["status"], "succeeded")
        self.assertEqual(procs.list_records(h.state), [])

    def test_process_record_removed_on_failure(self):
        h = Harness(self).start()
        self.assertEqual(h.done(h.job(py("raise SystemExit(3)")))["status"], "failed")
        self.assertEqual(procs.list_records(h.state), [])

    def test_token_never_in_sent_data(self):
        h = Harness(self).start()
        job_id = h.job(py(f"import sys; t = {TOKEN[:9]!r} + {TOKEN[9:]!r}; print('clave=' + t); print('err ' + t, file=sys.stderr); raise SystemExit(1)"))
        job = h.done(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("***", h.messages(job_id)[0])
        self.assertNotIn(TOKEN, json.dumps([c["body"] for c in h.factory.calls]))
        self.assertNotIn(TOKEN, json.dumps(h.factory.job(job_id)))
        self.assertNotIn(TOKEN, json.dumps(h.factory.logs(job_id)))

    def test_handler_exception_closes_failed_and_agent_survives(self):
        calls = []

        def boom(worker, ctx):
            calls.append(ctx.id)
            if len(calls) == 1:
                raise RuntimeError("explotó")
            if len(calls) == 2:
                raise JobFailed("falla controlada")
            return Outcome.ok({"resultLine": None, "detail": "bien"})

        h = Harness(self, handlers={"run_process": boom}, max_concurrent=1).start()
        ids = [h.job(py("pass")) for _ in range(3)]
        jobs = [h.done(i) for i in ids]
        self.assertEqual([j["status"] for j in jobs], ["failed", "failed", "succeeded"])
        self.assertIn("explotó", jobs[0]["errorMessage"])
        self.assertEqual(jobs[1]["errorMessage"], "falla controlada")

    def test_result_and_error_limits(self):
        def big(worker, ctx):
            return Outcome.ok({"resultLine": "RESULTADO: OK", "detail": "d" * 50000})

        def bigerr(worker, ctx):
            return Outcome.fail("e" * 5000)

        h = Harness(self, handlers={"run_process": big, "run_queue": bigerr}).start()
        a = h.job(py("pass"))
        b = h.factory.add_job("run_queue", {})
        ra = h.done(a)
        self.assertEqual(ra["status"], "succeeded")
        self.assertLessEqual(len(json.dumps(ra["result"]).encode()), 20 * 1024)
        rb = h.done(b)
        self.assertEqual((rb["status"], len(rb["errorMessage"])), ("failed", 2000))

    def test_prepare_process_hook(self):
        finished = []

        class Custom(Worker):
            def prepare_process(self, job, argv):
                return {"env": {"ACC_TOKEN": "SECRET-ACC-77", "OTRA": "valor"}, "secrets": ["SECRET-ACC-77"],
                        "on_finish": finished.append}

        h = Harness(self, worker_cls=Custom).start()
        job_id = h.job(py("import os; print(os.environ['ACC_TOKEN'], os.environ['OTRA'])"))
        self.assertEqual(h.done(job_id)["status"], "succeeded")
        self.assertEqual(h.messages(job_id)[0], "*** valor")
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0]["exit_code"], 0)
        self.assertNotIn("SECRET-ACC-77", json.dumps([c["body"] for c in h.factory.calls]))

    def test_default_prepare_process_is_empty(self):
        h = Harness(self)
        prep = h.worker.prep_for({"id": "x"}, ["a"])
        self.assertEqual((prep.env, tuple(prep.secrets), prep.on_finish), ({}, (), None))

    def test_heavy_process_waits_for_slot(self):
        slots_dir = os.path.join(tempfile.mkdtemp(prefix="heavy-test-"))
        self.addCleanup(shutil.rmtree, slots_dir, ignore_errors=True)
        env = {"QUEUE_HEAVY_DIR": slots_dir, "QUEUE_HEAVY_SLOTS": "1"}
        with mock.patch.dict(os.environ, env):
            holder = HeavySlots(dir=slots_dir, slots=1)
            self.assertTrue(holder.acquire())
            self.addCleanup(holder.release)
            h = Harness(self, heavy_codes=("heavy",), heavy_slots=1).start()
            job_id = h.job(py("print('corrió')"), code="heavy")
            self.assertTrue(h.factory.wait_for(
                lambda: any("esperando cupo" in m for m in h.messages(job_id)), 5))
            self.assertEqual(h.factory.job(job_id)["status"], "running")
            holder.release()
            job = h.done(job_id)
            self.assertEqual(job["status"], "succeeded")
            self.assertTrue(os.path.isdir(os.path.join(h.state, "locks")))

    def test_cancel_while_waiting_for_slot(self):
        slots_dir = tempfile.mkdtemp(prefix="heavy-test-")
        self.addCleanup(shutil.rmtree, slots_dir, ignore_errors=True)
        with mock.patch.dict(os.environ, {"QUEUE_HEAVY_DIR": slots_dir, "QUEUE_HEAVY_SLOTS": "1"}):
            holder = HeavySlots(dir=slots_dir, slots=1)
            self.assertTrue(holder.acquire())
            self.addCleanup(holder.release)
            h = Harness(self, heavy_codes=("heavy",), heavy_slots=1).start()
            job_id = h.job(py("print('no debe correr')"), code="heavy")
            self.assertTrue(h.factory.wait_for(lambda: any("esperando cupo" in m for m in h.messages(job_id)), 5))
            h.factory.request_cancel(job_id)
            self.assertEqual(h.done(job_id)["status"], "cancelled")
            self.assertNotIn("no debe correr", h.messages(job_id))

    def test_lost_job_cancels_process(self):
        h = Harness(self).start()
        job_id = h.job(py("import os,time; print(os.getpid(), flush=True); time.sleep(60)"))
        self.assertTrue(h.factory.wait_for(lambda: h.factory.logs(job_id)))
        pid = int(h.messages(job_id)[0])
        h.factory.expire_lease(job_id)
        h.factory.add_job("run_process", {"processCode": "x"}, process={"argv": py("pass")})  # dispara el barrido al reclamar
        self.assertTrue(h.factory.wait_for(lambda: not alive(pid), 10))
        self.assertEqual(h.factory.job(job_id)["status"], "failed")
        self.assertEqual(h.factory.job(job_id)["errorMessage"], "lease_expired")


if __name__ == "__main__":
    unittest.main()
