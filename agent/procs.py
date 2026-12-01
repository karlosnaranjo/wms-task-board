"""Registro de procesos lanzados por el agente, para que al arrancar se maten los huérfanos (TASK-6).

Un archivo por trabajo: `<state_dir>/procs/<jobId>.json` con `{jobId, pgid, started_at, starttime}`.
`starttime` es el campo 22 de `/proc/<pgid>/stat` (ticks desde el arranque del sistema): junto con el `pgid`
identifica al proceso aunque el sistema reutilice el número. Solo stdlib.
"""
import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone

log = logging.getLogger("agent.procs")

PROCS_DIR = "procs"
_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")


def procs_dir(state_dir):
    return os.path.join(state_dir, PROCS_DIR)


def _record_path(state_dir, job_id):
    return os.path.join(procs_dir(state_dir), _SAFE_RE.sub("_", str(job_id)) + ".json")


def read_starttime(pid, proc_root="/proc"):
    """Campo 22 (`starttime`) de `/proc/<pid>/stat` como entero, o None si el proceso no existe o no se puede leer."""
    try:
        with open(os.path.join(proc_root, str(int(pid)), "stat"), "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
        # El campo 2 (`comm`) puede llevar espacios y paréntesis: se corta tras el ÚLTIMO ")".
        fields = raw[raw.rindex(")") + 2:].split()
        return int(fields[19])  # campo 22 = índice 19 tras el campo 2
    except (OSError, ValueError, IndexError):
        return None


def register(state_dir, job_id, pgid):
    """Escribe de forma atómica el registro del proceso del trabajo. Devuelve el diccionario escrito."""
    record = {
        "jobId": job_id,
        "pgid": int(pgid),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "starttime": read_starttime(pgid),
    }
    directory = procs_dir(state_dir)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, _record_path(state_dir, job_id))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return record


def unregister(state_dir, job_id):
    """Borra el registro (idempotente). True si existía."""
    try:
        os.unlink(_record_path(state_dir, job_id))
        return True
    except FileNotFoundError:
        return False


def list_records(state_dir):
    """Todos los registros válidos (lista de diccionarios, ordenada por `started_at`). Ignora archivos corruptos."""
    directory = procs_dir(state_dir)
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    records = []
    for name in names:
        if not name.endswith(".json") or name.startswith("."):
            continue
        try:
            with open(os.path.join(directory, name), "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("pgid"), int) and "jobId" in data:
                records.append(data)
        except (OSError, ValueError):
            log.warning("registro de proceso ilegible: %s", name)
    records.sort(key=lambda r: str(r.get("started_at", "")))
    return records
