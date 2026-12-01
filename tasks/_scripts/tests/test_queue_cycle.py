"""Ciclo completo de run_queue.main() con un `claude` simulado.

Ejecuta el bucle real del ejecutor (lanzar, vigilar, terminar, estado, órdenes de control, cuentas) sin Docker, sin
Kanban, sin red y sin tocar el HOME real: TB/ROOT/HOME/cuota viven en un directorio temporal y `kanban`, `ensure_infra`,
`agent_model`, `is_merged` se sustituyen. El `claude` simulado es un script Python que lee su guion de un archivo.
"""
import contextlib
import copy
import io
import json
import os
import signal
import stat
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import queue_guard  # noqa: E402
import run_queue  # noqa: E402

SENTINELS = {"FAKE_TOKEN_ONE": "sk-sentinel-uno-7f3a9c1d", "FAKE_TOKEN_TWO": "sk-sentinel-dos-b82e44a0"}
CASE_TIMEOUT = 30

# `claude` simulado: se invoca como [bin, "-p", prompt, "--model", ..., "--output-format", "stream-json", "--verbose"].
FAKE_CLAUDE = r'''#!{python}
import json, os, re, sys, time

sc = json.load(open(os.environ["FAKE_SCENARIO"]))
prompt = sys.argv[sys.argv.index("-p") + 1]
card = re.search(r"CARD=(\S+)", prompt).group(1)
account = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR", "")) or None
var = (sc.get("token_vars") or {{}}).get(account)
with open(os.path.join(sc["probe_dir"], "calls.jsonl"), "a") as f:     # fuera del TB: solo hechos, nunca el valor
    f.write(json.dumps({{"card": card, "account": account, "pid": os.getpid(),
                         "token_ok": bool(var) and os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") == os.environ.get(var)}}) + "\n")


def out(obj):
    print(json.dumps(obj, separators=(",", ":")), flush=True)     # compacto, como el CLI real (read_result lo exige)


out({{"type": "system", "subtype": "init"}})
if account in (sc.get("rate_limited") or []):
    reset = time.time() + 3600
    out({{"type": "rate_limit_event", "rate_limit_info": {{"status": "rejected", "resetsAt": reset, "unifiedWindows": {{
        "five_hour": {{"utilization": 1.0, "resetsAt": reset}}, "seven_day": {{"utilization": 0.4}}}}}}}})
    out({{"type": "assistant", "message": {{"model": "<synthetic>", "content": [
        {{"type": "text", "text": "You've hit your 5-hour limit"}}]}}}})
    sys.exit(1)                                  # el CLI imprime el aviso y sale
out({{"type": "rate_limit_event", "rate_limit_info": {{"status": "allowed", "unifiedWindows": {{
    "five_hour": {{"utilization": 0.1, "resetsAt": time.time() + 3600}}, "seven_day": {{"utilization": 0.2}}}}}}}})
end = time.time() + sc.get("sleep", 0.5)
while time.time() < end:
    time.sleep(0.05)
os.makedirs(sc["marker_dir"], exist_ok=True)
open(os.path.join(sc["marker_dir"], card), "w").write("merged")
out({{"type": "result", "total_cost_usd": 0.01, "result": "Listo.\nRESULTADO: OK"}})
'''


def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


class CycleBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.tb = os.path.join(self.root, "tb")
        self.ws = os.path.join(self.root, "ws")
        self.home = os.path.join(self.root, "home")
        self.probe = os.path.join(self.root, "probe")
        self.markers = os.path.join(self.root, "markers")
        for d in (self.ws, self.home, self.probe, os.path.join(self.tb, "tasks", "_queues")):
            os.makedirs(d)
        with open(os.path.join(self.tb, "tasks", "_queues", "PROMPT_TARJETA.md"), "w") as f:
            f.write("CARD={number} TITLE={title} ID={card_id} REPOS={repos} DEPENDS={depends} "
                    "NOTE={context_note} MODEL={agent_model}\n")
        with open(os.path.join(self.tb, "config.local.json"), "w") as f:
            json.dump({"tags": {"ia": 1}, "developer": {"user_id": 2},
                       "sprint_budget": {"size_gate": {"max_repos_touched": 2}, "session_ceiling_hours": 1}}, f)
        self.claude = os.path.join(self.root, "fake_claude.py")
        with open(self.claude, "w") as f:
            f.write(FAKE_CLAUDE.format(python=sys.executable))
        os.chmod(self.claude, os.stat(self.claude).st_mode | stat.S_IXUSR)
        self.queue_file = os.path.join(self.tb, "tasks", "_queues", "cyc.json")
        with open(self.queue_file, "w") as f:
            json.dump({"name": "cyc", "cards": [
                {"number": "A", "id": 101, "repos": ["back"], "depends": []},
                {"number": "B", "id": 102, "repos": ["back"], "depends": ["A"]}]}, f)
        self.qdir = os.path.join(self.tb, "tasks", "_queues")
        self.status_path = os.path.join(self.qdir, "cyc.status.json")
        self.state_path = os.path.join(self.qdir, "cyc.state.json")
        self.control_path = os.path.join(self.qdir, "cyc.control.json")
        self.scenario(sleep=0.5)

        self.history = []                                   # cada status que el ejecutor escribió, en orden
        real_write = run_queue.write_status

        def recording_write(path, status):
            self.history.append(json.loads(json.dumps(status)))
            return real_write(path, status)

        def fake_is_merged(queue, n):
            return os.path.exists(os.path.join(self.markers, n))

        patches = [
            mock.patch.object(run_queue, "TB", self.tb), mock.patch.object(run_queue, "ROOT", self.ws),
            mock.patch.object(run_queue, "kanban", lambda *a: "{}"),
            mock.patch.object(run_queue, "ensure_infra", lambda: None),
            mock.patch.object(run_queue, "agent_model", SimpleNamespace(get_model=lambda: "sonnet", sync=lambda m: [])),
            mock.patch.object(run_queue, "POLL_SECONDS", 0.2),
            mock.patch.object(run_queue, "write_status", recording_write),
            mock.patch.object(run_queue.Queue, "is_merged", fake_is_merged),
            mock.patch.object(queue_guard, "QUOTA_FILE", os.path.join(self.home, ".cache", "queue_guard", "quota.json")),
            mock.patch.dict(os.environ, {"HOME": self.home, "FAKE_SCENARIO": os.path.join(self.root, "scenario.json"),
                                         **SENTINELS}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for sig in (signal.SIGINT, signal.SIGTERM):          # main() instala sus propios manejadores
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        self.errors = []
        self.output = ""

    # ---- utilidades ----
    def scenario(self, **kw):
        sc = {"probe_dir": self.probe, "marker_dir": self.markers, **kw}
        with open(os.path.join(self.root, "scenario.json"), "w") as f:
            json.dump(sc, f)

    def calls(self):
        try:
            with open(os.path.join(self.probe, "calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def write_control(self, seq, command):
        tmp = self.control_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"seq": seq, "command": command}, f)
        os.replace(tmp, self.control_path)

    def wait_for(self, pred, what, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return
            time.sleep(0.02)
        raise AssertionError(f"tiempo agotado esperando: {what}")

    def helper(self, fn):
        """Corre `fn` en un hilo auxiliar (la prueba controla la cola como lo haría Factory, escribiendo archivos)."""
        def run():
            try:
                fn()
            except BaseException as e:  # noqa: BLE001
                self.errors.append(e)
                signal.raise_signal(signal.SIGINT)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def run_main(self, *extra, helper=None):
        """Ejecuta run_queue.main() en el hilo principal con tope de tiempo; devuelve la salida impresa."""
        timed_out = []
        watchdog = threading.Timer(CASE_TIMEOUT, lambda: (timed_out.append(1), signal.raise_signal(signal.SIGINT)))
        watchdog.daemon = True
        buf = io.StringIO()
        argv = ["run_queue.py", "--queue", self.queue_file, "--claude-bin", self.claude, *extra]
        t = self.helper(helper) if helper else None
        watchdog.start()
        try:
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(buf):
                run_queue.main()
        finally:
            watchdog.cancel()
        if t:
            t.join(5)
        self.output += buf.getvalue()
        if self.errors:
            raise self.errors[0]
        self.assertFalse(timed_out, "la cola se colgó (tope de tiempo)\n" + buf.getvalue())
        return buf.getvalue()

    def load(self, path):
        with open(path) as f:
            return json.load(f)

    def card_status(self, status, key):
        return next(c for c in status["cards"] if c["key"] == key)["status"]

    def first_index(self, pred):
        return next((i for i, h in enumerate(self.history) if pred(h)), None)


class FullCycleTest(CycleBase):
    def test_status_through_the_cycle(self):
        self.run_main()
        states = [h["state"] for h in self.history]
        self.assertEqual(states[0], "queued")                                  # estado inicial
        self.assertIn("running", states)
        self.assertEqual(states[-1], "done")
        self.assertLess(states.index("queued"), states.index("running"))
        # tarjeta A: queued -> running -> done; B espera en queued mientras A corre (comparten repo y dependencia)
        seq = [self.card_status(h, "A") for h in self.history]
        self.assertLess(seq.index("queued"), seq.index("running"))
        self.assertLess(seq.index("running"), seq.index("done"))
        self.assertTrue(any(self.card_status(h, "A") == "running" and self.card_status(h, "B") == "queued"
                            for h in self.history))
        final = self.load(self.status_path)
        self.assertEqual(final["schema"], 1)
        self.assertEqual(final["state"], "done")
        self.assertEqual(final["project"], "factory")
        for c in final["cards"]:
            self.assertEqual(c["status"], "done")
            self.assertEqual(c["result"], "OK")
        self.assertEqual([c["card"] for c in self.calls()], ["A", "B"])
        state = self.load(self.state_path)
        self.assertEqual((state["A"]["status"], state["B"]["status"]), ("done", "done"))

    def test_pause_does_not_launch_second_card_and_resume_does(self):
        seen = {}

        def helper():
            self.wait_for(lambda: any(self.card_status(h, "A") == "running" for h in list(self.history)), "A en marcha")
            self.write_control(1, "pause")
            self.wait_for(lambda: any(h["state"] == "paused" for h in list(self.history)), "cola en pausa")
            time.sleep(1.2)                                                   # varias vueltas del bucle estando en pausa
            seen["calls_while_paused"] = [c["card"] for c in self.calls()]
            seen["status_while_paused"] = self.load(self.status_path)
            self.write_control(2, "resume")

        self.scenario(sleep=0.8)
        self.run_main(helper=helper)
        self.assertEqual(seen["calls_while_paused"], ["A"])                    # B no se lanzó en pausa
        self.assertEqual(seen["status_while_paused"]["state"], "paused")
        self.assertEqual(self.card_status(seen["status_while_paused"], "B"), "queued")
        self.assertEqual([c["card"] for c in self.calls()], ["A", "B"])        # y con resume sí
        paused_at = self.first_index(lambda h: h["state"] == "paused")
        b_running = self.first_index(lambda h: self.card_status(h, "B") == "running")
        self.assertLess(paused_at, b_running)
        final = self.load(self.status_path)
        self.assertEqual(final["state"], "done")
        self.assertEqual([c["status"] for c in final["cards"]], ["done", "done"])

    def _cancel_first_run(self):
        self.scenario(sleep=30)                                               # la sesión nunca termina sola

        def helper():
            self.wait_for(lambda: any(self.card_status(h, "A") == "running" for h in list(self.history)), "A en marcha")
            self.wait_for(lambda: self.calls(), "claude simulado arrancado")
            self.write_control(1, "cancel")

        self.run_main(helper=helper)

    def test_cancel_ends_session_and_leaves_cancelled(self):
        self._cancel_first_run()
        final = self.load(self.status_path)
        self.assertEqual(final["state"], "cancelled")
        self.assertEqual(final["schema"], 1)
        self.assertEqual(self.card_status(final, "A"), "queued")
        state = self.load(self.state_path)
        self.assertEqual(state["A"]["status"], "pending")
        self.assertEqual(state["A"]["note"], "cancelada por orden")
        self.assertEqual(state["A"]["attempts"], 0)                           # no gasta el intento
        self.assertEqual(state["B"]["status"], "pending")
        self.assertEqual(state["_control_seq"], 1)
        calls = self.calls()
        self.assertEqual([c["card"] for c in calls], ["A"])                   # B nunca se lanzó
        self.assertFalse(_alive(calls[0]["pid"]), "la sesión de claude sigue viva tras cancelar")
        self.assertFalse(os.path.exists(os.path.join(self.markers, "A")))

    def test_same_control_seq_is_not_reapplied_on_resume(self):
        self._cancel_first_run()
        self.assertEqual(self.load(self.status_path)["state"], "cancelled")
        control_before = self.load(self.control_path)
        self.history.clear()
        self.scenario(sleep=0.3)
        self.run_main()                                                        # mismo state y mismo control.json (seq 1)
        self.assertEqual(self.load(self.control_path), control_before)
        self.assertNotIn("cancelled", [h["state"] for h in self.history])
        final = self.load(self.status_path)
        self.assertEqual(final["state"], "done")
        self.assertEqual([c["status"] for c in final["cards"]], ["done", "done"])
        self.assertEqual(self.load(self.state_path)["_control_seq"], 1)
        self.assertNotIn("Orden de control #1", self.output.split("Cola cyc:")[-1])


class AccountsTest(CycleBase):
    def setUp(self):
        super().setUp()
        self.dirs = {}
        for key in ("acc1", "acc2"):
            self.dirs[key] = os.path.join(self.root, key)
            os.makedirs(self.dirs[key])
        self.accounts_file = os.path.join(self.root, "accounts.json")
        with open(self.accounts_file, "w") as f:                               # solo el NOMBRE de la variable, nunca el valor
            json.dump([{"key": "acc1", "config_dir": self.dirs["acc1"], "token_env": "FAKE_TOKEN_ONE"},
                       {"key": "acc2", "config_dir": self.dirs["acc2"], "token_env": "FAKE_TOKEN_TWO"}], f)

    def test_quota_on_first_account_retries_with_second_and_token_never_written(self):
        self.scenario(sleep=0.4, rate_limited=["acc1"],
                      token_vars={"acc1": "FAKE_TOKEN_ONE", "acc2": "FAKE_TOKEN_TWO"})
        self.run_main("--accounts", self.accounts_file)
        calls = self.calls()
        self.assertEqual([(c["card"], c["account"]) for c in calls],
                         [("A", "acc1"), ("A", "acc2"), ("B", "acc2")])
        self.assertTrue(all(c["token_ok"] for c in calls), "el token no llegó al entorno del hijo")
        state = self.load(self.state_path)
        self.assertEqual(state["A"]["status"], "done")
        self.assertEqual(state["A"]["attempts"], 1)                            # la cuota no gastó el intento
        self.assertEqual(state["A"]["account"], "acc2")
        self.assertEqual(state["B"]["account"], "acc2")                        # acc1 sigue agotada
        final = self.load(self.status_path)
        self.assertEqual(final["state"], "done")
        self.assertEqual(final["usage"]["account"], "acc2")
        self.assertEqual(next(c for c in final["cards"] if c["key"] == "A")["account"], "acc2")
        self.assertIn("cortada por cuota de la cuenta acc1", self.output)
        quota = self.load(os.path.join(self.home, ".cache", "queue_guard", "quota.acc1.json"))
        self.assertEqual(quota["status"], "rejected")
        # centinelas: ni en el TB, ni en los logs, ni en la salida, ni en NINGÚN archivo del árbol temporal
        for name, value in SENTINELS.items():
            self.assertNotIn(value, self.output)
            hits = []
            for base, _, files in os.walk(self.root):
                for fn in files:
                    p = os.path.join(base, fn)
                    with open(p, "rb") as f:
                        if value.encode() in f.read():
                            hits.append(p)
            self.assertEqual(hits, [], f"el valor de {name} apareció en disco")
        self.assertTrue(os.path.isdir(os.path.join(self.tb, "tasks", "_logs", "cyc")))


if __name__ == "__main__":
    unittest.main()
