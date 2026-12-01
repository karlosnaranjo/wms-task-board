"""Chequeos de arranque del agente (TASK-6). Funciones con rutas inyectables; solo stdlib.

(a) modo de límites, (b) llaves SSH que no deberían estar, (c) workspaces existentes y (d) procesos huérfanos
de una corrida anterior. Nada de esto imprime secretos: de una llave solo se registra el nombre del archivo
y su huella pública; de un proceso, el id del trabajo y el pgid.
"""
import fnmatch
import logging
import os
import signal
import subprocess
import time
from dataclasses import dataclass

from . import procs, runner

log = logging.getLogger("agent.startup")

SSH_KEY_PATTERNS = ("id_*", "*.pem")
ORPHAN_TERM_WAIT = 5.0
ORPHAN_KILL_WAIT = 2.0


# -- (a) modo de límites -------------------------------------------------------------------------
def describe_limit_mode(mode, limits=None):
    """Mensaje claro del modo de límites elegido."""
    if mode == runner.MODE_SYSTEMD:
        extra = ""
        if limits is not None:
            extra = f" (memoria {limits.memory_mb} MB, CPU {limits.cpu_percent}%, tareas {limits.tasks})"
        return f"Límites de recursos: systemd (systemd-run --user --scope){extra}."
    return ("Límites de recursos: modo reducido (rlimit): sin systemd de usuario solo se limita el número de procesos; "
            "la memoria y la CPU de los procesos no quedan acotadas.")


def detect_limit_mode(path=None, detector=runner.detect_limit_mode, limits=None):
    """Devuelve `(modo, mensaje)`; `detector` y `path` se inyectan en las pruebas."""
    mode = detector(path) if path is not None else detector()
    return mode, describe_limit_mode(mode, limits)


# -- (b) llaves SSH ------------------------------------------------------------------------------
@dataclass(frozen=True)
class KeyReport:
    name: str  # nombre del archivo (nunca la ruta ni el contenido)
    fingerprint: str  # "" si no se pudo calcular
    allowed: bool


def list_key_files(ssh_dir):
    """Archivos de clave privada de `ssh_dir` (`id_*`, `*.pem`; sin `.pub`), ordenados. Vacío si no existe."""
    try:
        names = sorted(os.listdir(ssh_dir))
    except OSError:
        return []
    out = []
    for name in names:
        if name.endswith(".pub"):
            continue
        if not any(fnmatch.fnmatch(name, pat) for pat in SSH_KEY_PATTERNS):
            continue
        full = os.path.join(ssh_dir, name)
        if os.path.isfile(full):
            out.append(full)
    return out


def fingerprint_of(key_path, search_path=None, timeout=10.0):
    """Huella (`SHA256:...`) de un archivo de clave con `ssh-keygen -lf`; "" si no se puede. No devuelve nada más."""
    env = {"PATH": search_path if search_path is not None else os.environ.get("PATH", runner.DEFAULT_PATH)}
    try:
        proc = subprocess.run(["ssh-keygen", "-lf", key_path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, timeout=timeout, text=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    for token in proc.stdout.split():
        if token.startswith(("SHA256:", "MD5:")):
            return token
    return ""


def _norm_fp(value):
    value = value.strip()
    return value[len("SHA256:"):] if value.upper().startswith("SHA256:") else value


def check_ssh_keys(ssh_dir, allowed, fingerprint=fingerprint_of):
    """Revisa cada llave: devuelve `[KeyReport]` y registra una advertencia por cada huella no permitida."""
    allowed_set = {_norm_fp(a) for a in (allowed or ())}
    reports = []
    for path in list_key_files(ssh_dir):
        name = os.path.basename(path)
        fp = fingerprint(path) or ""
        ok = bool(fp) and _norm_fp(fp) in allowed_set
        reports.append(KeyReport(name, fp, ok))
        if ok:
            log.info("llave SSH permitida: %s %s", name, fp)
        elif fp:
            log.warning("llave no permitida: debe llegar solo a servidores de pruebas (%s, %s)", name, fp)
        else:
            log.warning("llave no permitida: no se pudo calcular su huella, debe llegar solo a servidores de pruebas (%s)",
                        name)
    if not reports:
        log.info("sin llaves SSH en %s", ssh_dir)
    return reports


# -- (c) workspaces ------------------------------------------------------------------------------
def check_workspaces(workspaces):
    """`(existentes, faltantes)` como listas de projectId; registra los que faltan."""
    present, missing = [], []
    for project_id, ws in workspaces.items():
        (present if os.path.isdir(ws.path) else missing).append(project_id)
    for project_id in missing:
        log.warning("workspace del proyecto %s no existe: sus trabajos fallarán", project_id)
    if present:
        log.info("workspaces disponibles: %s", ", ".join(present))
    return present, missing


# -- (d) procesos huérfanos ----------------------------------------------------------------------
def group_alive(pgid):
    """True si el grupo de procesos existe. `PermissionError` = existe pero no es nuestro (se considera vivo)."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_owned(pgid):
    """True si podemos señalar el grupo (es del mismo usuario)."""
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return False


def _wait_group_dead(pgid, seconds, poll=0.05, sleep=time.sleep):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not group_alive(pgid):
            return True
        sleep(poll)
    return not group_alive(pgid)


def _terminate_group(pgid, term_wait, kill_wait):
    """SIGTERM al grupo y, si sigue vivo pasado `term_wait`, SIGKILL. Devuelve 'term' | 'kill' | 'survived'."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return "term"
    if _wait_group_dead(pgid, term_wait):
        return "term"
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return "term"
    return "kill" if _wait_group_dead(pgid, kill_wait) else "survived"


def kill_orphans(state_dir, term_wait=ORPHAN_TERM_WAIT, kill_wait=ORPHAN_KILL_WAIT, proc_root="/proc"):
    """Termina los grupos de procesos que dejó una corrida anterior y borra los registros de `procs/`.

    Por cada registro: grupo muerto -> solo se borra el registro; grupo vivo cuyo líder tiene otra hora de inicio
    que la registrada (`starttime`) o que no es nuestro -> el pid fue reutilizado, NO se mata, solo se borra el
    registro; grupo vivo y misma hora de inicio -> SIGTERM, y SIGKILL pasado `term_wait`. Si el líder ya no existe
    pero el grupo sí, es el grupo original (el kernel no reutiliza un número que sigue siendo pgid), se mata.
    Devuelve `{"killed": [jobId], "survived": [jobId], "reused": [jobId], "stale": [jobId]}`.
    """
    summary = {"killed": [], "survived": [], "reused": [], "stale": []}
    for record in procs.list_records(state_dir):
        job_id, pgid = record["jobId"], record["pgid"]
        if pgid <= 1:  # defensa: nunca señalar init ni "todo el mundo"
            summary["reused"].append(job_id)
            procs.unregister(state_dir, job_id)
            continue
        if not group_alive(pgid):
            summary["stale"].append(job_id)
            log.info("registro de proceso ya terminado, se limpia (trabajo %s)", job_id)
            procs.unregister(state_dir, job_id)
            continue
        current = procs.read_starttime(pgid, proc_root=proc_root)
        recorded = record.get("starttime")
        same = current is None or (recorded is not None and recorded == current)
        if not same or not _group_owned(pgid):
            summary["reused"].append(job_id)
            log.warning("el pid %s del trabajo %s fue reutilizado por otro proceso: no se toca", pgid, job_id)
            procs.unregister(state_dir, job_id)
            continue
        how = _terminate_group(pgid, term_wait, kill_wait)
        if how == "survived":
            summary["survived"].append(job_id)
            log.error("no se pudo terminar el grupo %s del trabajo %s; se conserva el registro", pgid, job_id)
            continue
        summary["killed"].append(job_id)
        log.warning("proceso huérfano terminado (trabajo %s, grupo %s, %s)", job_id, pgid,
                    "SIGTERM" if how == "term" else "SIGKILL")
        procs.unregister(state_dir, job_id)
    return summary


# -- todo junto ----------------------------------------------------------------------------------
def run_startup_checks(config, ssh_dir=None, limit_mode=None, orphan_term_wait=ORPHAN_TERM_WAIT):
    """Corre (a)-(d) sin que un fallo de uno impida los demás. Devuelve un dict con los resultados."""
    report = {}
    steps = (
        ("limit_mode", lambda: detect_limit_mode(
            detector=(lambda: limit_mode) if limit_mode else runner.detect_limit_mode, limits=config.limits)),
        ("ssh_keys", lambda: check_ssh_keys(
            ssh_dir if ssh_dir is not None else os.path.expanduser("~/.ssh"), config.ssh_allowed_fingerprints)),
        ("workspaces", lambda: check_workspaces(config.workspaces)),
        ("orphans", lambda: kill_orphans(config.state_dir, term_wait=orphan_term_wait)),
    )
    for name, step in steps:
        try:
            report[name] = step()
        except Exception:
            log.exception("falló el chequeo de arranque '%s'", name)
            report[name] = None
    mode_msg = report["limit_mode"]
    if mode_msg:
        log.info(mode_msg[1])
    return report
