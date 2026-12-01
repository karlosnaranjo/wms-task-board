"""Pruebas de agent/startup.py y agent/__main__.py: procesos reales, ssh-keygen simulado y Factory falso."""
import contextlib
import io
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from agent import __main__ as entry
from agent import procs, startup
from agent.config import AgentConfig, Limits, Workspace, load_config, parse_config
from agent.tests.fake_factory import FakeFactory
from agent.worker import HANDLERS

PY = sys.executable
TOKEN = "fag_SENTINEL-TOKEN-9f3a7c"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    return True


def spawn_group(ignore_term=False):
    """Hijo líder de su propio grupo con un nieto; devuelve (Popen, pid_nieto). Un hilo lo cosecha al morir."""
    code = ("import signal,subprocess,sys,time\n"
            + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore_term else "")
            + "c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
              "print(c.pid, flush=True)\ntime.sleep(60)\n")
    proc = subprocess.Popen([PY, "-c", code], stdout=subprocess.PIPE, start_new_session=True, text=True)
    child = int(proc.stdout.readline())
    threading.Thread(target=lambda: (proc.wait(), proc.stdout.close()), daemon=True).start()
    return proc, child


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="startup-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = os.path.join(self.tmp, "state")

    def kill_later(self, proc):
        def cleanup():
            try:
                os.killpg(proc.pid, 9)
            except (ProcessLookupError, PermissionError):
                pass
        self.addCleanup(cleanup)


class OrphansTest(TmpCase):
    def wait_dead(self, pid, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if not alive(pid):
                return True
            time.sleep(0.05)
        return False

    def test_live_orphan_group_is_terminated_and_record_removed(self):
        proc, child = spawn_group()
        self.kill_later(proc)
        procs.register(self.state, "job-1", proc.pid)
        summary = startup.kill_orphans(self.state, term_wait=3)
        self.assertEqual(summary["killed"], ["job-1"])
        self.assertTrue(self.wait_dead(proc.pid))
        self.assertTrue(self.wait_dead(child))
        self.assertEqual(procs.list_records(self.state), [])

    def test_sigterm_ignoring_orphan_gets_sigkill(self):
        proc, child = spawn_group(ignore_term=True)
        self.kill_later(proc)
        procs.register(self.state, "job-2", proc.pid)
        summary = startup.kill_orphans(self.state, term_wait=0.4, kill_wait=3)
        self.assertEqual(summary["killed"], ["job-2"])
        self.assertTrue(self.wait_dead(proc.pid))
        self.assertTrue(self.wait_dead(child))

    def test_reused_pid_is_not_killed(self):
        proc, child = spawn_group()
        self.kill_later(proc)
        record = procs.register(self.state, "job-3", proc.pid)
        self.assertIsNotNone(record["starttime"])
        path = os.path.join(procs.procs_dir(self.state), "job-3.json")
        record["starttime"] += 12345  # simula que el pid hoy es otro proceso
        with open(path, "w") as fh:
            json.dump(record, fh)
        with self.assertLogs("agent.startup", "WARNING"):
            summary = startup.kill_orphans(self.state, term_wait=0.3)
        self.assertEqual(summary["reused"], ["job-3"])
        self.assertTrue(alive(proc.pid))
        self.assertTrue(alive(child))
        self.assertEqual(procs.list_records(self.state), [])

    def test_dead_process_only_cleans_record(self):
        proc = subprocess.Popen([PY, "-c", "pass"], start_new_session=True)
        proc.wait()
        procs.register(self.state, "job-4", proc.pid)
        summary = startup.kill_orphans(self.state, term_wait=0.3)
        self.assertEqual(summary["stale"], ["job-4"])
        self.assertEqual(procs.list_records(self.state), [])

    def test_no_state_dir_is_fine(self):
        self.assertEqual(startup.kill_orphans(os.path.join(self.tmp, "nada")),
                         {"killed": [], "survived": [], "reused": [], "stale": []})


class SshKeysTest(TmpCase):
    def setUp(self):
        super().setUp()
        self.ssh = os.path.join(self.tmp, "ssh")
        os.makedirs(self.ssh)
        self.secret = "SECRETO-PRIVADO-DE-LA-LLAVE"
        for name in ("id_ed25519", "id_ed25519.pub", "prod.pem", "config", "known_hosts", "notas.txt"):
            with open(os.path.join(self.ssh, name), "w") as fh:
                fh.write(self.secret if not name.endswith(".pub") else "ssh-ed25519 PUBLICA")
        # ssh-keygen simulado: una huella por archivo, según el nombre
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        script = os.path.join(self.bin, "ssh-keygen")
        with open(script, "w") as fh:
            fh.write('#!/bin/sh\ncase "$2" in\n'
                     '  *id_ed25519) echo "256 SHA256:AAAAtest user@host (ED25519)";;\n'
                     '  *prod.pem) echo "3072 SHA256:BBBBprod root@srv (RSA)";;\n'
                     '  *) exit 1;;\nesac\n')
        os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)

    def fp(self, path):
        return startup.fingerprint_of(path, search_path=self.bin)

    def test_lists_only_private_key_files(self):
        names = [os.path.basename(p) for p in startup.list_key_files(self.ssh)]
        self.assertEqual(names, ["id_ed25519", "prod.pem"])
        self.assertEqual(startup.list_key_files(os.path.join(self.tmp, "no")), [])

    def test_fingerprint_via_ssh_keygen_and_failure(self):
        self.assertEqual(self.fp(os.path.join(self.ssh, "id_ed25519")), "SHA256:AAAAtest")
        self.assertEqual(self.fp(os.path.join(self.ssh, "config")), "")
        self.assertEqual(startup.fingerprint_of(os.path.join(self.ssh, "id_ed25519"), search_path="/nonexistent"), "")

    def test_allowed_and_not_allowed_fingerprints(self):
        with self.assertLogs("agent.startup", "INFO") as cm:
            reports = startup.check_ssh_keys(self.ssh, ["SHA256:AAAAtest"], fingerprint=self.fp)
        by_name = {r.name: r for r in reports}
        self.assertTrue(by_name["id_ed25519"].allowed)
        self.assertFalse(by_name["prod.pem"].allowed)
        text = "\n".join(cm.output)
        self.assertIn("llave no permitida: debe llegar solo a servidores de pruebas", text)
        self.assertIn("prod.pem", text)
        self.assertEqual(sum("llave no permitida" in line for line in cm.output), 1)
        self.assertNotIn(self.secret, text)
        self.assertNotIn(self.ssh, text)  # ni la ruta completa

    def test_unreadable_fingerprint_counts_as_not_allowed(self):
        with self.assertLogs("agent.startup", "WARNING") as cm:
            reports = startup.check_ssh_keys(self.ssh, ["SHA256:AAAAtest"], fingerprint=lambda p: "")
        self.assertTrue(all(not r.allowed for r in reports))
        self.assertEqual(len(cm.output), 2)


class SmallChecksTest(TmpCase):
    def test_limit_mode_messages(self):
        mode, msg = startup.detect_limit_mode(detector=lambda: "systemd", limits=Limits())
        self.assertEqual(mode, "systemd")
        self.assertIn("systemd", msg)
        mode, msg = startup.detect_limit_mode(path="/nonexistent")
        self.assertEqual(mode, "rlimit")
        self.assertIn("rlimit", msg)

    def test_workspaces(self):
        ok = os.path.join(self.tmp, "ok")
        os.makedirs(ok)
        with self.assertLogs("agent.startup", "WARNING"):
            present, missing = startup.check_workspaces(
                {"a": Workspace(path=ok), "b": Workspace(path=os.path.join(self.tmp, "falta"))})
        self.assertEqual((present, missing), (["a"], ["b"]))


class ExampleFilesTest(TmpCase):
    def test_example_json_loads_and_ignores_comment(self):
        with open(os.path.join(ROOT, "agent", "agent.example.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertIn("_comment", data)
        ws = os.path.join(self.tmp, "proj")
        os.makedirs(ws)
        data["workspaces"]["PROJECT_ID"]["path"] = ws  # la ruta de ejemplo no existe en esta máquina
        path = os.path.join(self.tmp, "agent.json")
        with open(path, "w") as fh:
            json.dump(data, fh)
        config = load_config(path, env={"FACTORY_AGENT_TOKEN": "fag_REEMPLAZAR"})
        self.assertEqual(config.factory_url, "https://factory.example.com")
        self.assertEqual(list(config.workspaces), ["PROJECT_ID"])
        self.assertEqual(len(config.ssh_allowed_fingerprints), 1)

    def test_templates_have_no_real_secret(self):
        with open(os.path.join(ROOT, "agent", "agent.env.example")) as fh:
            self.assertIn("FACTORY_AGENT_TOKEN=fag_REEMPLAZAR", fh.read())
        with open(os.path.join(ROOT, "agent", "deploy", "factory-agent.service")) as fh:
            text = fh.read()
        for needle in ("ExecStart=/usr/bin/python3 -m agent --config %h/agent/agent.json",
                       "EnvironmentFile=%h/agent/agent.env", "Restart=on-failure", "NoNewPrivileges=yes"):
            self.assertIn(needle, text)
        self.assertNotIn("fag_", text)


class MainTest(TmpCase):
    def setUp(self):
        super().setUp()
        saved = dict(HANDLERS)  # main registra las colas en el HANDLERS global: se restaura
        self.addCleanup(lambda: (HANDLERS.clear(), HANDLERS.update(saved)))
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(self.project)
        self.ssh = os.path.join(self.tmp, "ssh")
        os.makedirs(self.ssh)
        self.factory = FakeFactory(token=TOKEN).start()
        self.addCleanup(self.factory.stop)
        self.cfg = os.path.join(self.tmp, "agent.json")
        self.write_config()
        self.env = {"FACTORY_AGENT_TOKEN": TOKEN}

    def write_config(self, **extra):
        data = {"_comment": "x", "factoryUrl": self.factory.url, "pollSeconds": 0.05, "stateDir": self.state,
                "workspaces": {"proj-1": {"path": self.project}}, **extra}
        with open(self.cfg, "w") as fh:
            json.dump(data, fh)

    def call(self, **kw):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = entry.main(["--config", self.cfg], env=self.env, install_signals=False, ssh_dir=self.ssh,
                              limit_mode="rlimit", **kw)
        return code, err.getvalue()

    def test_missing_token_exits_with_clear_error(self):
        self.env = {}
        code, err = self.call()
        self.assertEqual(code, entry.EXIT_CONFIG)
        self.assertIn("FACTORY_AGENT_TOKEN", err)
        self.assertNotIn("fag_", err)

    def test_bad_token_prefix_does_not_print_value(self):
        self.env = {"FACTORY_AGENT_TOKEN": "SECRETO-sin-prefijo"}
        code, err = self.call()
        self.assertEqual(code, entry.EXIT_CONFIG)
        self.assertNotIn("SECRETO", err)

    def test_missing_config_file(self):
        os.unlink(self.cfg)
        code, err = self.call()
        self.assertEqual(code, entry.EXIT_CONFIG)
        self.assertIn("no existe", err)

    def test_second_instance_with_same_lock_is_refused(self):
        with entry.InstanceLock(self.state):
            code, err = self.call(stop_event=threading.Event())
        self.assertEqual(code, entry.EXIT_LOCKED)
        self.assertIn("otro agente", err)
        # liberado el candado, ya se puede tomar
        with entry.InstanceLock(self.state):
            pass

    def test_orphans_are_not_killed_when_lock_is_held_by_another_agent(self):
        proc, _ = spawn_group()
        self.kill_later(proc)
        procs.register(self.state, "job-x", proc.pid)
        with entry.InstanceLock(self.state):
            self.assertEqual(self.call(stop_event=threading.Event())[0], entry.EXIT_LOCKED)
        self.assertTrue(alive(proc.pid))
        self.assertEqual(len(procs.list_records(self.state)), 1)

    def test_start_and_orderly_stop_registers_queue_handlers_and_kills_orphans(self):
        orphan, _ = spawn_group()
        self.kill_later(orphan)
        procs.register(self.state, "job-old", orphan.pid)
        stop = threading.Event()
        result = {}
        thread = threading.Thread(
            target=lambda: result.update(code=self.call(stop_event=stop, orphan_term_wait=3)[0]), daemon=True)
        thread.start()
        self.addCleanup(lambda: (stop.set(), thread.join(15)))
        job_id = self.factory.add_job("run_queue", {})
        self.assertTrue(self.factory.wait_status(job_id, ("succeeded", "failed", "cancelled"), 15))
        self.assertNotEqual(self.factory.job(job_id).get("errorMessage"), "tipo no implementado")
        self.assertTrue(any(c for c in self.factory.calls_to("/claim")))
        # el huérfano de la corrida anterior ya no existe y el candado está tomado mientras corre
        end = time.time() + 5
        while alive(orphan.pid) and time.time() < end:
            time.sleep(0.05)
        self.assertFalse(alive(orphan.pid))
        self.assertEqual(procs.list_records(self.state), [])
        with self.assertRaises(entry.AlreadyRunning):
            entry.InstanceLock(self.state).acquire()
        stop.set()
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["code"], entry.EXIT_OK)
        with entry.InstanceLock(self.state):  # candado liberado al salir
            pass


if __name__ == "__main__":
    unittest.main()
