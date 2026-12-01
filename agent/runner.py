"""Ejecutor de procesos del agente: sin intérprete de comandos, carpeta confinada, entorno limpio, límites,
cancelación del grupo y candados (por proyecto y de cupos pesados de la máquina).

Solo biblioteca estándar. Los candados usan ``fcntl.flock`` sobre archivos, igual que ``tasks/_scripts/_heavy.sh``:
el núcleo libera el candado cuando muere su dueño, así que un cupo de un proceso muerto queda libre solo.
"""
import errno
import fcntl
import hashlib
import logging
import os
import re
import resource
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("agent.runner")

RESULT_RE = re.compile(r"^RESULTADO:\s*(OK|FALLÓ|FALLO|BLOQUEADA)(?:\s*\[([^\]]*)\])?(?:\s*[—-]\s*(.+))?$")
BASE_ENV_KEYS = ("PATH", "HOME", "LANG", "TZ", "USER")
DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
KILL_AFTER = 10.0       # segundos entre SIGTERM y SIGKILL
DRAIN_SECONDS = 2.0     # espera de la salida pendiente tras terminar el proceso
LOCK_POLL = 0.5         # sondeo de los candados
MODE_SYSTEMD, MODE_RLIMIT = "systemd", "rlimit"


class RunnerError(Exception):
    """Error base del ejecutor."""


class CwdError(RunnerError):
    """La carpeta de trabajo pedida no es válida o escapa de la carpeta del proyecto."""


class SpawnError(RunnerError):
    """No se pudo lanzar el proceso."""


# --------------------------------------------------------------------------- carpeta y entorno

def resolve_cwd(workspace, workdir):
    """Une `workspace` con el `workdir` relativo y confina el resultado dentro de `workspace` (tras realpath).

    Rechaza ruta absoluta, cualquier componente `..`, bytes nulos y enlaces simbólicos que escapan.
    `workdir` vacío o None equivale a la carpeta del proyecto."""
    root = os.path.realpath(workspace)
    if workdir is None or workdir == "":
        workdir = "."
    if not isinstance(workdir, str) or "\x00" in workdir:
        raise CwdError("workdir inválido")
    if os.path.isabs(workdir) or workdir.startswith(("/", "\\")):
        raise CwdError("workdir no puede ser una ruta absoluta")
    if ".." in re.split(r"[\\/]+", workdir):
        raise CwdError("workdir no puede contener '..'")
    target = os.path.realpath(os.path.join(root, workdir))
    if target != root and not target.startswith(root + os.sep):
        raise CwdError("workdir escapa de la carpeta del proyecto")
    if not os.path.isdir(target):
        raise CwdError("workdir no es una carpeta existente")
    return target


def build_env(extra=None, base=None):
    """Entorno base limpio (PATH, HOME, LANG, TZ, USER) más lo pasado explícitamente.

    Las variables `CLAUDE_*` / `CLAUDECODE` heredadas se descartan; las que el llamador pasa en `extra` se respetan."""
    base = os.environ if base is None else base
    env = {k: base[k] for k in BASE_ENV_KEYS if base.get(k)}
    env.setdefault("PATH", DEFAULT_PATH)
    for k in [k for k in env if k.startswith("CLAUDE_") or k == "CLAUDECODE"]:
        del env[k]
    for k, v in (extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[str(k)] = str(v)
    return env


# --------------------------------------------------------------------------- límites

def _ok(argv, path, timeout):
    try:
        r = subprocess.run(argv, env={"PATH": path}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=timeout, shell=False)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_limit_mode(path=None, timeout=5.0):
    """'systemd' si `systemd-run --user --scope` y `systemctl --user` responden; si no, 'rlimit'."""
    path = os.environ.get("PATH", DEFAULT_PATH) if path is None else path
    if not (shutil.which("systemd-run", path=path) and shutil.which("systemctl", path=path)):
        return MODE_RLIMIT
    if _ok(["systemctl", "--user", "show-environment"], path, timeout) and \
            _ok(["systemd-run", "--user", "--scope", "--quiet", "true"], path, timeout):
        return MODE_SYSTEMD
    return MODE_RLIMIT


_warned = False
_warn_lock = threading.Lock()


def _warn_once(msg):
    global _warned
    with _warn_lock:
        if _warned:
            return
        _warned = True
    log.warning(msg)


def systemd_argv(argv, limits):
    """Envuelve `argv` con systemd-run --scope y los límites de `limits` (sin intérprete)."""
    out = ["systemd-run", "--user", "--scope", "--quiet"]
    if limits is not None:
        out += ["-p", f"MemoryMax={int(limits.memory_mb)}M", "-p", f"CPUQuota={int(limits.cpu_percent)}%",
                "-p", f"TasksMax={int(limits.tasks)}"]
    return out + list(argv)


def make_preexec(limits, memory=False):
    """`preexec_fn` que fija RLIMIT_NPROC (y RLIMIT_AS solo si `memory`). None si no hay nada que fijar."""
    if limits is None:
        return None
    tasks = int(limits.tasks) if limits.tasks else 0
    mem = int(limits.memory_mb) * 1024 * 1024 if memory and limits.memory_mb else 0
    if not tasks and not mem:
        return None

    def _apply():
        if tasks:
            resource.setrlimit(resource.RLIMIT_NPROC, (tasks, tasks))
        if mem:
            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    return _apply


# --------------------------------------------------------------------------- candados

class _FlockBase:
    """Candado exclusivo sobre uno de varios archivos, con espera cancelable. El núcleo lo libera si el dueño muere."""

    def __init__(self, poll=LOCK_POLL):
        self.poll = poll
        self._fd = None
        self.index = None

    def _paths(self):
        raise NotImplementedError

    def _prepare(self):
        pass

    def _try(self):
        for i, path in enumerate(self._paths()):
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)   # O_CLOEXEC por omisión: no lo heredan los hijos
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                os.close(fd)
                if e.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                continue
            self._fd, self.index = fd, i
            return True
        return False

    def acquire(self, cancel_event=None, timeout=None):
        """True si quedó tomado; False si se canceló o venció `timeout`. Espera con sondeo corto."""
        if self._fd is not None:
            return True
        self._prepare()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return False
            if self._try():
                return True
            if deadline is not None and time.monotonic() >= deadline:
                return False
            if cancel_event is not None:
                cancel_event.wait(self.poll)
            else:
                time.sleep(self.poll)

    def release(self):
        fd, self._fd, self.index = self._fd, None, None
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    @property
    def held(self):
        return self._fd is not None

    def __enter__(self):
        if not self.acquire():
            raise RunnerError("no se pudo tomar el candado")
        return self

    def __exit__(self, *exc):
        self.release()


def default_heavy_dir():
    return os.environ.get("QUEUE_HEAVY_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "queue_guard", "heavy")


def env_heavy_slots(default=2):
    """`QUEUE_HEAVY_SLOTS` si está definida y es un entero >= 0; si no, `default`."""
    try:
        v = int(os.environ["QUEUE_HEAVY_SLOTS"])
        return v if v >= 0 else default
    except (KeyError, ValueError):
        return default


class HeavySlots(_FlockBase):
    """Cupos de pruebas pesadas a nivel de máquina: mismos archivos `slot-<i>.lock` y mismo `flock` que `_heavy.sh`.

    `slots=None` -> `QUEUE_HEAVY_SLOTS` (2 por omisión). `slots<=0` -> sin límite (acquire devuelve True al instante)."""

    def __init__(self, dir=None, slots=None, poll=LOCK_POLL):
        super().__init__(poll)
        self.dir = dir or default_heavy_dir()
        self.slots = env_heavy_slots(2) if slots is None else int(slots)

    @classmethod
    def from_config(cls, heavy_slots, dir=None, poll=LOCK_POLL):
        """Como los scripts: si `QUEUE_HEAVY_SLOTS` está definida manda sobre el valor de la configuración."""
        return cls(dir, env_heavy_slots(heavy_slots), poll)

    def _prepare(self):
        os.makedirs(self.dir, exist_ok=True)

    def _paths(self):
        return [os.path.join(self.dir, f"slot-{i}.lock") for i in range(self.slots)]

    def acquire(self, cancel_event=None, timeout=None):
        if self.slots <= 0:
            return True
        return super().acquire(cancel_event, timeout)

    def release(self):
        super().release()


class ProjectLock(_FlockBase):
    """Candado exclusivo por proyecto: `<state_dir>/locks/<projectId>-<hash>.lock`."""

    def __init__(self, dir, project_id, poll=LOCK_POLL):
        super().__init__(poll)
        pid = str(project_id or "")
        if not pid:
            raise ValueError("project_id vacío")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", pid)[:64]
        self.dir = os.path.join(dir, "locks")
        self.path = os.path.join(self.dir, f"{safe}-{hashlib.sha1(pid.encode()).hexdigest()[:8]}.lock")

    def _prepare(self):
        os.makedirs(self.dir, exist_ok=True)

    def _paths(self):
        return [self.path]


# --------------------------------------------------------------------------- ejecución

def parse_result_line(line):
    """('OK'|'FALLÓ'|'BLOQUEADA', detalle|None) de una línea RESULTADO:, o None. FALLO se normaliza a FALLÓ."""
    m = RESULT_RE.match(line or "")
    if not m:
        return None
    status = "FALLÓ" if m.group(1) == "FALLO" else m.group(1)
    return status, m.group(3)


def parse_result_block(line):
    """(código|None, detalle|None) de `RESULTADO: BLOQUEADA [codigo] — motivo`; (None, None) si no es RESULTADO:."""
    m = RESULT_RE.match(line or "")
    if not m:
        return None, None
    return (m.group(2) or "").strip() or None, m.group(3)


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _killpg(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _cancel_group(proc, pgid, kill_after):
    """SIGTERM al grupo; SIGKILL si algo del grupo sigue vivo pasados `kill_after` segundos."""
    _killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + kill_after
    while time.monotonic() < deadline:
        proc.poll()                       # recoge al líder para que no quede zombi reteniendo el grupo
        if not _group_alive(pgid):
            return
        time.sleep(0.05)
    _killpg(pgid, signal.SIGKILL)


def _spawn(argv, cwd, env, limits, limit_mode, rlimit_memory):
    argv = [str(a) for a in argv]
    if not argv:
        raise SpawnError("argv vacío")
    mode = limit_mode or detect_limit_mode()
    preexec = None
    if limits is not None:
        if mode == MODE_SYSTEMD:
            argv = systemd_argv(argv, limits)
        else:
            _warn_once("systemd-run no disponible: los límites se aplican con setrlimit (RLIMIT_NPROC"
                       + (", RLIMIT_AS)" if rlimit_memory else "; sin límite de memoria ni de CPU)"))
            preexec = make_preexec(limits, rlimit_memory)
    try:
        return subprocess.Popen(argv, shell=False, start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, env=env,
                                text=True, encoding="utf-8", errors="replace", bufsize=1, preexec_fn=preexec)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise SpawnError(f"no se pudo lanzar el proceso: {e.__class__.__name__}") from e


def run(argv, cwd, env, limits, on_line, cancel_event, heavy_lock=None, project_lock=None, on_start=None,
        limit_mode=None, kill_after=KILL_AFTER, rlimit_memory=False):
    """Ejecuta `argv` (sin intérprete) y devuelve `{exit_code, cancelled, result_line, duration, lock_wait}`.

    - `env`: variables explícitas que se suman al entorno base limpio (ver `build_env`).
    - `limits`: `agent.config.Limits` o None. `limit_mode`: 'systemd' | 'rlimit' | None (autodetecta).
    - `on_line(texto)`: una llamada por línea (el llamador ya redacta). `on_start(pgid)`: justo tras lanzar.
    - Candados: primero `project_lock`, luego `heavy_lock`; se sueltan en orden inverso, también si falla o se cancela.
      Si se cancela mientras espera un candado no se lanza nada: `{exit_code: None, cancelled: True, ...}`.
    - Cancelación: SIGTERM al grupo y SIGKILL a los `kill_after` s si algo sigue vivo; `cancelled=True`."""
    cancel_event = cancel_event or threading.Event()
    held = []
    t_lock = time.monotonic()
    try:
        for lock in (project_lock, heavy_lock):
            if lock is None:
                continue
            if not lock.acquire(cancel_event):
                return {"exit_code": None, "cancelled": True, "result_line": None, "duration": 0.0,
                        "lock_wait": time.monotonic() - t_lock}
            held.append(lock)
        lock_wait = time.monotonic() - t_lock
        return _run_held(argv, cwd, env, limits, on_line, cancel_event, on_start, limit_mode, kill_after,
                         rlimit_memory, lock_wait)
    finally:
        for lock in reversed(held):
            try:
                lock.release()
            except OSError:
                log.exception("no se pudo soltar un candado")


def _run_held(argv, cwd, env, limits, on_line, cancel_event, on_start, limit_mode, kill_after, rlimit_memory,
              lock_wait):
    t0 = time.monotonic()
    proc = _spawn(argv, cwd, build_env(env), limits, limit_mode, rlimit_memory)
    pgid = proc.pid          # start_new_session=True: el líder es su propio grupo
    if on_start is not None:
        try:
            on_start(pgid)
        except Exception:
            log.exception("on_start falló")
    last = [None]

    def reader():
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if RESULT_RE.match(line):
                last[0] = line
            if on_line is not None:
                try:
                    on_line(line)
                except Exception:
                    log.exception("on_line falló")

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    cancelled = False
    try:
        while proc.poll() is None:
            if cancel_event.wait(0.05):
                cancelled = True
                _cancel_group(proc, pgid, kill_after)
                break
        proc.wait()
        th.join(DRAIN_SECONDS)
    except BaseException:
        _killpg(pgid, signal.SIGKILL)
        proc.wait()
        raise
    finally:
        _killpg(pgid, signal.SIGKILL)       # un hijo que sobrevive en el grupo no se queda huérfano
        th.join(DRAIN_SECONDS)
        try:
            proc.stdout.close()
        except OSError:
            pass
    return {"exit_code": proc.returncode, "cancelled": cancelled, "result_line": last[0],
            "duration": time.monotonic() - t0, "lock_wait": lock_wait}
