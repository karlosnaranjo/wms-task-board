"""Pruebas de agent/runner.py con procesos reales y tiempos cortos."""
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from agent import runner
from agent.config import Limits
from agent.runner import (CwdError, HeavySlots, ProjectLock, SpawnError, build_env, detect_limit_mode, parse_result_line,
                          resolve_cwd, run)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = sys.executable


def py(code):
    return [PY, "-c", code]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # un zombi cuenta como muerto
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def wait_dead(pid, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not alive(pid):
            return True
        time.sleep(0.02)
    return not alive(pid)


def go(argv, **kw):
    lines = []
    res = run(argv, kw.pop("cwd", None), kw.pop("env", None), kw.pop("limits", None), lines.append,
              kw.pop("cancel_event", threading.Event()), **kw)
    return res, lines


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="runner-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.procs = []
        self.addCleanup(self._kill_procs)

    def _kill_procs(self):
        for p in self.procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            p.wait()
            if p.stdout:
                p.stdout.close()
            if p.stdin:
                p.stdin.close()

    def holder(self, code):
        """Proceso real (grupo propio) que imprime una línea al tomar el candado y espera a que cierren su stdin."""
        p = subprocess.Popen([PY, "-c", code], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                             start_new_session=True)
        self.procs.append(p)
        self.assertTrue(p.stdout.readline().startswith("GOT"))
        return p

    def heavy_holder(self, dir_, slots):
        return self.holder(
            "import sys\nfrom agent.runner import HeavySlots\n"
            f"h=HeavySlots({dir_!r},{slots},poll=0.02)\nassert h.acquire()\nprint('GOT',h.index,flush=True)\nsys.stdin.read()")


class TestRunBasics(TmpCase):
    def test_output_exit_code_and_result_line(self):
        res, lines = go(py("print('hola'); print('RESULTADO: OK — todo bien'); print('cola'); raise SystemExit(3)"),
                        cwd=self.tmp)
        self.assertEqual(lines, ["hola", "RESULTADO: OK — todo bien", "cola"])
        self.assertEqual(res["exit_code"], 3)
        self.assertFalse(res["cancelled"])
        self.assertEqual(res["result_line"], "RESULTADO: OK — todo bien")   # la última que cumple, no la última línea
        self.assertGreater(res["duration"], 0)

    def test_result_line_is_the_last_matching_and_stderr_is_merged(self):
        res, lines = go(py("import sys\nprint('RESULTADO: OK')\nprint('err', file=sys.stderr)\nprint('RESULTADO: FALLO - x')"))
        self.assertIn("err", lines)
        self.assertEqual(res["result_line"], "RESULTADO: FALLO - x")
        res, _ = go(py("print('sin resultado')"))
        self.assertIsNone(res["result_line"])

    def test_parse_result_line(self):
        self.assertEqual(parse_result_line("RESULTADO: OK"), ("OK", None))
        self.assertEqual(parse_result_line("RESULTADO:BLOQUEADA — falta token"), ("BLOQUEADA", "falta token"))
        self.assertEqual(parse_result_line("RESULTADO: FALLO - mal"), ("FALLÓ", "mal"))
        self.assertEqual(parse_result_line("RESULTADO: FALLÓ"), ("FALLÓ", None))
        self.assertIsNone(parse_result_line("RESULTADO: TAL VEZ"))
        self.assertIsNone(parse_result_line("x RESULTADO: OK"))

    def test_no_shell_and_new_session(self):
        seen = {}
        real = subprocess.Popen

        def spy(*a, **kw):
            seen.update(kw)
            seen["argv"] = a[0]
            return real(*a, **kw)
        with mock.patch.object(runner.subprocess, "Popen", spy):
            res, lines = go(["echo", "a; echo b | cat $HOME"], limit_mode="rlimit")
        self.assertIs(seen["shell"], False)
        self.assertIs(seen["start_new_session"], True)
        self.assertIsInstance(seen["argv"], list)
        self.assertEqual(lines, ["a; echo b | cat $HOME"])      # los metacaracteres llegan literales
        self.assertEqual(res["exit_code"], 0)

    def test_on_start_receives_the_process_group(self):
        got = []
        res, lines = go(py("import os; print(os.getpgid(0), os.getpid())"), on_start=got.append)
        pgid, pid = map(int, lines[0].split())
        self.assertEqual(got, [pgid])
        self.assertEqual(pgid, pid)

    def test_clean_env(self):
        poisoned = {"PATH": os.environ.get("PATH", ""), "HOME": "/h", "LANG": "C", "TZ": "UTC", "USER": "u",
                    "SECRET_X": "s", "CLAUDE_CODE_OAUTH_TOKEN": "tok", "CLAUDECODE": "1", "CLAUDE_PID": "5"}
        with mock.patch.dict(os.environ, poisoned, clear=True):
            res, lines = go(py("import os; print(sorted(os.environ))"), env={"FOO": "bar", "CLAUDE_CONFIG_DIR": "/c"})
            self.assertEqual(build_env()["HOME"], "/h")
        shown = eval(lines[0])
        for k in ("PATH", "HOME", "LANG", "TZ", "USER", "FOO", "CLAUDE_CONFIG_DIR"):
            self.assertIn(k, shown)
        for k in ("SECRET_X", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDECODE", "CLAUDE_PID"):
            self.assertNotIn(k, shown)

    def test_spawn_error(self):
        with self.assertRaises(SpawnError):
            go(["/no/existe/este-binario"], limit_mode="rlimit")
        with self.assertRaises(SpawnError):
            go([])


class TestResolveCwd(TmpCase):
    def test_confinement(self):
        ws = os.path.join(self.tmp, "ws")
        os.makedirs(os.path.join(ws, "sub", "deep"))
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(ws, "escape"))
        os.symlink("sub", os.path.join(ws, "inner"))
        real = os.path.realpath(ws)
        self.assertEqual(resolve_cwd(ws, None), real)
        self.assertEqual(resolve_cwd(ws, "."), real)
        self.assertEqual(resolve_cwd(ws, "sub/deep"), os.path.join(real, "sub", "deep"))
        self.assertEqual(resolve_cwd(ws, "inner"), os.path.join(real, "sub"))      # enlace interno permitido
        for bad in ("..", "../outside", "sub/../../outside", "sub\\..\\x", outside, "/etc", "escape", "escape/x",
                    "falta", "a\x00b"):
            with self.subTest(workdir=bad), self.assertRaises(CwdError):
                resolve_cwd(ws, bad)

    def test_prefix_sibling_is_not_inside(self):
        ws = os.path.join(self.tmp, "ws")
        os.makedirs(ws)
        os.makedirs(os.path.join(self.tmp, "ws-evil"))
        os.symlink(os.path.join(self.tmp, "ws-evil"), os.path.join(ws, "l"))
        with self.assertRaises(CwdError):
            resolve_cwd(ws, "l")


class TestCancel(TmpCase):
    def test_cancel_kills_the_whole_group(self):
        code = ("import subprocess, sys, time\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "print('CHILD', c.pid, flush=True)\ntime.sleep(60)")
        ev, pids = threading.Event(), []

        def on_line(t):
            if t.startswith("CHILD"):
                pids.append(int(t.split()[1]))
                ev.set()
        t0 = time.monotonic()
        res = run(py(code), None, None, None, on_line, ev)
        self.assertTrue(res["cancelled"])
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(res["exit_code"], -signal.SIGTERM)
        self.assertTrue(wait_dead(pids[0]), "el hijo del grupo sobrevivió")

    def test_sigkill_after_deadline_for_stubborn_group(self):
        code = ("import signal, subprocess, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
                "print('CHILD', c.pid, flush=True)\n"
                "while True: time.sleep(1)")
        ev, pids = threading.Event(), []

        def on_line(t):
            if t.startswith("CHILD"):
                pids.append(int(t.split()[1]))
                time.sleep(0.3)       # deja que el líder instale su SIG_IGN antes de cancelar (ya lo hizo: va antes del print)
                ev.set()
        t0 = time.monotonic()
        res = run(py(code), None, None, None, on_line, ev, kill_after=0.5)
        self.assertTrue(res["cancelled"])
        self.assertEqual(res["exit_code"], -signal.SIGKILL)
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertTrue(wait_dead(pids[0]))

    def test_surviving_child_is_killed_after_normal_exit(self):
        code = ("import subprocess, sys\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdout=subprocess.DEVNULL,"
                " stderr=subprocess.DEVNULL)\nprint('CHILD', c.pid)")
        res, lines = go(py(code))
        self.assertEqual(res["exit_code"], 0)
        self.assertTrue(wait_dead(int(lines[0].split()[1])))

    def test_child_holding_the_pipe_does_not_block_forever(self):
        code = ("import subprocess, sys\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\nprint('CHILD', c.pid)")
        with mock.patch.object(runner, "DRAIN_SECONDS", 0.3):
            t0 = time.monotonic()
            res, lines = go(py(code))
        self.assertLess(time.monotonic() - t0, 5)
        self.assertTrue(wait_dead(int(lines[0].split()[1])))


class TestLimits(TmpCase):
    def fake_bin(self, sysd_rc=0, ctl_rc=0):
        d = os.path.join(self.tmp, "bin")
        os.makedirs(d, exist_ok=True)
        shim = ('#!/bin/sh\nlog="$(dirname "$0")/args.txt"\necho "$@" > "$log"\n'
                f'[ "$1" = "--user" ] && [ "$2" = "--scope" ] && [ {sysd_rc} -ne 0 ] && exit {sysd_rc}\n'
                'while :; do case "$1" in --user|--scope|--quiet) shift;; -p) shift 2;; true) exit 0;; *) break;; esac; done\nexec "$@"\n')
        for name, body in (("systemd-run", shim), ("systemctl", f"#!/bin/sh\nexit {ctl_rc}\n")):
            p = os.path.join(d, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
        return d

    def test_detect_limit_mode(self):
        self.assertEqual(detect_limit_mode(path=self.fake_bin()), "systemd")
        self.assertEqual(detect_limit_mode(path=self.fake_bin(ctl_rc=1)), "rlimit")
        self.assertEqual(detect_limit_mode(path=self.fake_bin(sysd_rc=1)), "rlimit")
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        self.assertEqual(detect_limit_mode(path=empty), "rlimit")

    def test_systemd_mode_wraps_with_scope_and_limits(self):
        d = self.fake_bin()
        limits = Limits(memory_mb=512, cpu_percent=150, tasks=300)
        res, lines = go(py("print('dentro')"), env={"PATH": d + os.pathsep + os.environ["PATH"]}, limits=limits,
                        limit_mode="systemd")
        self.assertEqual((res["exit_code"], lines), (0, ["dentro"]))
        with open(os.path.join(d, "args.txt")) as f:
            args = f.read()
        self.assertTrue(args.startswith("--user --scope --quiet -p MemoryMax=512M -p CPUQuota=150% -p TasksMax=300 "))
        self.assertEqual(runner.systemd_argv(["x", "y"], limits)[:5],
                         ["systemd-run", "--user", "--scope", "--quiet", "-p"])

    def test_rlimit_fallback_applies_limits_and_warns_once(self):
        limits = Limits(memory_mb=4096, cpu_percent=100, tasks=3000)
        code = "import resource; print(resource.getrlimit(resource.RLIMIT_NPROC)[0], resource.getrlimit(resource.RLIMIT_AS)[0])"
        runner._warned = False
        with self.assertLogs("agent.runner", level="WARNING") as cm:
            res, lines = go(py(code), limits=limits, limit_mode="rlimit")
            go(py("pass"), limits=limits, limit_mode="rlimit")
        self.assertEqual(len(cm.records), 1)                       # advertencia única
        nproc, as_ = lines[0].split()
        self.assertEqual(int(nproc), 3000)
        self.assertEqual(int(as_), resource_infinity())            # memoria solo si se pidió

        res, lines = go(py(code), limits=limits, limit_mode="rlimit", rlimit_memory=True)
        self.assertEqual(int(lines[0].split()[1]), 4096 * 1024 * 1024)


def resource_infinity():
    import resource
    return resource.getrlimit(resource.RLIMIT_AS)[0]


class TestHeavySlots(TmpCase):
    def test_two_slots_three_processes_third_waits(self):
        d = os.path.join(self.tmp, "heavy")
        h1, h2 = self.heavy_holder(d, 2), self.heavy_holder(d, 2)
        third = HeavySlots(d, 2, poll=0.02)
        t0 = time.monotonic()
        self.assertFalse(third.acquire(timeout=0.3))                # sin cupo: espera y vence
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)
        h1.stdin.close()                                            # el primero termina y suelta su cupo
        h1.wait()
        self.assertTrue(third.acquire(timeout=3))
        self.assertTrue(third.held)
        other = HeavySlots(d, 2, poll=0.02)
        self.assertFalse(other.acquire(timeout=0.1))
        third.release()
        self.assertFalse(third.held)
        self.assertTrue(other.acquire(timeout=1))
        other.release()
        h2.stdin.close()

    def test_wait_is_cancelable(self):
        d = os.path.join(self.tmp, "heavy")
        self.heavy_holder(d, 1)
        ev = threading.Event()
        threading.Timer(0.2, ev.set).start()
        t0 = time.monotonic()
        self.assertFalse(HeavySlots(d, 1, poll=5).acquire(ev))       # el sondeo es largo pero cancelar despierta
        self.assertLess(time.monotonic() - t0, 2)

    def test_slot_of_a_dead_process_is_released(self):
        d = os.path.join(self.tmp, "heavy")
        h = self.heavy_holder(d, 1)
        mine = HeavySlots(d, 1, poll=0.02)
        self.assertFalse(mine.acquire(timeout=0.1))
        os.killpg(h.pid, signal.SIGKILL)                             # muere sin soltar nada
        h.wait()
        self.assertTrue(mine.acquire(timeout=2))
        mine.release()

    def test_same_files_and_flock_as_heavy_sh(self):
        if not shutil.which("flock"):
            self.skipTest("sin flock(1)")
        d = os.path.join(self.tmp, "heavy")
        os.makedirs(d)
        # exactamente lo que hace _heavy.sh: flock sobre HEAVY_DIR/slot-<i>.lock
        p = subprocess.Popen(["flock", os.path.join(d, "slot-0.lock"), "sleep", "30"], start_new_session=True)
        self.procs.append(p)
        time.sleep(0.2)
        hs = HeavySlots(d, 2, poll=0.02)
        self.assertTrue(hs.acquire(timeout=1))
        self.assertEqual(hs.index, 1)                                # slot-0 lo tiene el script
        self.assertEqual(sorted(os.listdir(d)), ["slot-0.lock", "slot-1.lock"])
        hs.release()

    def test_env_and_defaults(self):
        with mock.patch.dict(os.environ, {"QUEUE_HEAVY_SLOTS": "3", "QUEUE_HEAVY_DIR": "/x/y"}):
            h = HeavySlots()
            self.assertEqual((h.slots, h.dir), (3, "/x/y"))
            self.assertEqual(HeavySlots.from_config(1).slots, 3)
            self.assertEqual(HeavySlots("/d", 1).slots, 1)
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ["HOME"] = "/home/z"
            h = HeavySlots()
            self.assertEqual((h.slots, h.dir), (2, "/home/z/.cache/queue_guard/heavy"))
            self.assertEqual(HeavySlots.from_config(5).slots, 5)
        self.assertTrue(HeavySlots(self.tmp, 0).acquire())            # 0 = sin límite


class TestProjectLock(TmpCase):
    def test_exclusive_per_project_and_dead_owner(self):
        a, a2, b = (ProjectLock(self.tmp, "p1", poll=0.02), ProjectLock(self.tmp, "p1", poll=0.02),
                    ProjectLock(self.tmp, "p2", poll=0.02))
        self.assertTrue(a.acquire())
        self.assertTrue(os.path.isfile(a.path))
        self.assertEqual(os.path.dirname(a.path), os.path.join(self.tmp, "locks"))
        self.assertFalse(a2.acquire(timeout=0.1))
        self.assertTrue(b.acquire(timeout=0.1))                       # otro proyecto no espera
        a.release()
        self.assertTrue(a2.acquire(timeout=1))
        a2.release()
        b.release()
        h = self.holder(
            "import sys\nfrom agent.runner import ProjectLock\n"
            f"l=ProjectLock({self.tmp!r},'p1')\nassert l.acquire()\nprint('GOT',flush=True)\nsys.stdin.read()")
        self.assertFalse(a.acquire(timeout=0.1))
        os.killpg(h.pid, signal.SIGKILL)
        h.wait()
        self.assertTrue(a.acquire(timeout=2))
        a.release()

    def test_ids_with_odd_characters_do_not_collide_or_escape(self):
        x, y = ProjectLock(self.tmp, "a/b"), ProjectLock(self.tmp, "a_b")
        self.assertNotEqual(x.path, y.path)
        self.assertEqual(os.path.dirname(x.path), os.path.join(self.tmp, "locks"))
        with self.assertRaises(ValueError):
            ProjectLock(self.tmp, "")


class Recorder:
    def __init__(self, name, log, ok=True):
        self.name, self.log, self.ok = name, log, ok

    def acquire(self, cancel_event=None):
        self.log.append("acquire " + self.name)
        return self.ok

    def release(self):
        self.log.append("release " + self.name)


class TestRunLocks(TmpCase):
    def test_order_project_then_heavy_released_in_reverse(self):
        for code, cancel in (("print('x')", False), ("raise SystemExit(7)", False)):
            log = []
            res, _ = go(py(code), project_lock=Recorder("project", log), heavy_lock=Recorder("heavy", log),
                        on_start=lambda pg: log.append("start"))
            self.assertEqual(log, ["acquire project", "acquire heavy", "start", "release heavy", "release project"])

    def test_released_when_cancelled_while_running(self):
        log, ev = [], threading.Event()
        threading.Timer(0.3, ev.set).start()
        res, _ = go(py("import time; time.sleep(60)"), cancel_event=ev, project_lock=Recorder("project", log),
                    heavy_lock=Recorder("heavy", log))
        self.assertTrue(res["cancelled"])
        self.assertEqual(log[-2:], ["release heavy", "release project"])

    def test_released_when_spawn_fails(self):
        log = []
        with self.assertRaises(SpawnError):
            go(["/no/existe"], project_lock=Recorder("project", log), heavy_lock=Recorder("heavy", log),
               limit_mode="rlimit")
        self.assertEqual(log, ["acquire project", "acquire heavy", "release heavy", "release project"])

    def test_cancelled_while_waiting_for_a_slot_launches_nothing(self):
        d = os.path.join(self.tmp, "heavy")
        self.heavy_holder(d, 1)
        proj = ProjectLock(self.tmp, "p", poll=0.02)
        ev, started = threading.Event(), []
        threading.Timer(0.3, ev.set).start()
        res, lines = go(py("print('no debe correr')"), cancel_event=ev, project_lock=proj,
                        heavy_lock=HeavySlots(d, 1, poll=0.02), on_start=started.append)
        self.assertEqual((res["cancelled"], res["exit_code"], lines, started), (True, None, [], []))
        self.assertFalse(proj.held)                                  # el candado de proyecto ya se soltó
        self.assertTrue(ProjectLock(self.tmp, "p").acquire(timeout=0.5))

    def test_real_locks_are_free_after_run(self):
        d = os.path.join(self.tmp, "heavy")
        proj, heavy = ProjectLock(self.tmp, "p", poll=0.02), HeavySlots(d, 1, poll=0.02)
        res, lines = go(py("print('ok')"), project_lock=proj, heavy_lock=heavy)
        self.assertEqual((res["exit_code"], lines), (0, ["ok"]))
        self.assertFalse(proj.held or heavy.held)
        self.assertTrue(ProjectLock(self.tmp, "p").acquire(timeout=0.2))
        self.assertTrue(HeavySlots(d, 1).acquire(timeout=0.2))


if __name__ == "__main__":
    unittest.main()
