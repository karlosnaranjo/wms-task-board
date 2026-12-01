#!/usr/bin/env python3
"""queue_guard.py — vigilancia de una sesión `claude -p` lanzada por run_queue.py (solo stdlib).

Misma copia en enpiso-task-board, once11/task-board y factory/task-board: si se corrige aquí, copiar a los otros dos.

Qué resuelve (medido en los logs de las colas, 2026-11-13):
  1. "Atasco" que no era atasco: el runner miraba si el archivo de log crecía, pero los eventos `tool_progress` lo
     hacen crecer aunque la sesión esté dando vueltas. Aquí solo cuentan los eventos reales (`assistant` / `user`,
     incluidos los de los subagentes).
  2. Bucle de pruebas: un comando de pruebas que muere por el tope del comando (exit 124/143, "timed out",
     "Terminated") y se vuelve a lanzar igual. A la 2.ª muerte se corta la sesión y se relanza con una pista.
  3. Límites de cuota ("You've hit your 5-hour limit", `rate_limit_event` con estado distinto de `allowed`): el
     runner pausa hasta la hora de reinicio en vez de gastar reintentos de las tarjetas. La última lectura de
     cuota se comparte entre colas (archivo `~/.cache/queue_guard/quota.json`) para no lanzar sesiones nuevas
     cuando la ventana de 5 h ya casi se agotó.
"""
import json
import os
import re
import time

REAL_STALL_SECONDS = 20 * 60        # sin ningún evento assistant/user (incluye subagentes): una sola espera de comando dura ≤ 10 min
LOOP_KILLS = 3                      # comandos de pruebas cortados por tope antes de abortar la sesión
QUOTA_FILE = os.path.expanduser("~/.cache/queue_guard/quota.json")
QUOTA_LAUNCH_THRESHOLD = 0.95       # no se lanza una sesión nueva si la ventana de 5 h ya va por encima de esto
QUOTA_DEFAULT_WAIT = 20 * 60        # si no se sabe cuándo se reinicia la cuota
QUOTA_MAX_WAIT = 6 * 3600

TEST_CMD = re.compile(r"suite_runner|(?:back|front|app|web|socket)-test\.sh|\bjest\b|\bvitest\b|phpunit|artisan test|npm (?:run )?test")
CUT = re.compile(r"Exit code (?:124|143)|exit=?(?:124|143)\b|Command timed out|\bTerminated\b|Terminado")
LIMIT_TEXT = re.compile(r"hit your .{0,40}limit|monthly spend limit|usage limit reached|límite de uso", re.I)

LOOP_HINT = (
    "AVISO DEL RUNNER (intento anterior cortado): se detectaron comandos de pruebas que murieron por el tope de tiempo "
    "del comando (exit 124/143) y se relanzaron igual. Reglas para este intento: (1) los agentes de tarea NO corren la "
    "suite; como mucho un solo archivo de test de lo que tocaron; (2) la validación dirigida la corres tú, una vez por "
    "repo, al terminar todas las tareas, lanzada con `<repo>-test.sh --detach \"<patrón>\"` y esperada con "
    "`<repo>-test.sh --wait <id>` (repite la llamada mientras diga STILL_RUNNING); nunca encadenes varios archivos de "
    "prueba en un mismo comando (cada uno tarda ~90 s y el comando muere a los 2-10 min); (3) un comando que murió por "
    "tiempo nunca se relanza igual."
)
STALL_HINT = (
    "AVISO DEL RUNNER (intento anterior cortado): llevaba más de 20 min sin ningún avance real. Reanuda desde lo que "
    "ya está hecho (rama, commits, tareas) sin repetirlo, y no esperes procesos en segundo plano: si hace falta, "
    "lánzalos con `nohup` y sondea con `sleep` cortos."
)


def _quota_path(account=None):
    """Archivo compartido (sin cuenta) o `quota.<cuenta>.json` junto a él."""
    if not account:
        return QUOTA_FILE
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(account))
    return os.path.join(os.path.dirname(QUOTA_FILE), f"quota.{safe}.json")


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _usage(q):
    """Normaliza un registro de cuota a {five_hour, seven_day, resets_at, status}; ausente → None."""
    q = q or {}
    return {"five_hour": q.get("util"), "seven_day": q.get("sevenDay"),
            "resets_at": q.get("resetsAt"), "status": q.get("status")}


def read_quota(account=None):
    """Sin cuenta: el registro crudo compartido de siempre ({} si no hay). Con cuenta: el uso normalizado de esa cuenta."""
    if account:
        return _usage(_read_json(_quota_path(account)))
    return _read_json(QUOTA_FILE)


def read_usage(account=None):
    """Uso normalizado {five_hour, seven_day, resets_at, status} (sin cuenta, lee el archivo compartido)."""
    return _usage(_read_json(_quota_path(account)))


def _write_json(path, payload):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + f".{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(payload, f)
        os.replace(tmp, path)
    except OSError:
        pass


def write_quota(util, resets_at, status, account=None, seven_day=None):
    """Escribe el archivo compartido (igual que siempre) y, si hay cuenta, también `quota.<cuenta>.json` con la ventana de 7 días."""
    now = time.time()
    _write_json(QUOTA_FILE, {"util": util, "resetsAt": resets_at, "status": status, "ts": now})
    if account:
        _write_json(_quota_path(account), {"util": util, "sevenDay": seven_day, "resetsAt": resets_at,
                                           "status": status, "ts": now})


def quota_wait_seconds():
    """Segundos que conviene esperar antes de lanzar una sesión nueva (0 si hay cuota)."""
    q = read_quota()
    resets = q.get("resetsAt") or 0
    if q.get("ts", 0) < time.time() - 6 * 3600 or resets <= time.time():
        return 0
    if (q.get("util") or 0) >= QUOTA_LAUNCH_THRESHOLD or not str(q.get("status", "allowed")).startswith("allowed"):
        return min(QUOTA_MAX_WAIT, int(resets - time.time()) + 60)
    return 0


class Watch:
    """Lee el log stream-json de una sesión de forma incremental."""

    def __init__(self, log_path, account=None):
        self.path = log_path
        self.account = account
        self._usage = {"five_hour": None, "seven_day": None, "resets_at": None, "status": None}
        self.offset = os.path.getsize(log_path) if os.path.exists(log_path) else 0
        self.buf = b""
        self.last_progress = time.time()
        self.pending = {}                # tool_use_id -> comando de pruebas
        self.cuts = 0
        self.quota_until = None          # epoch si la sesión chocó con un límite
        self.quota_hit = False

    def poll(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return
        if not data:
            return
        self.offset += len(data)
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            if raw.startswith(b"{"):
                try:
                    self._event(json.loads(raw.decode("utf-8", "ignore")))
                except ValueError:
                    pass

    def _event(self, j):
        t = j.get("type")
        if t == "rate_limit_event":
            info = j.get("rate_limit_info") or {}
            windows = info.get("unifiedWindows") or {}
            win = windows.get("five_hour") or {}
            util = win.get("utilization", 0)
            seven = (windows.get("seven_day") or {}).get("utilization")
            resets = info.get("resetsAt") or win.get("resetsAt")
            status = info.get("status", "allowed")
            self._usage = {"five_hour": win.get("utilization"), "seven_day": seven,
                           "resets_at": resets, "status": info.get("status")}
            write_quota(util, resets, status, account=self.account, seven_day=seven)
            if not str(status).startswith("allowed"):
                self.quota_hit, self.quota_until = True, resets
            return
        if t not in ("assistant", "user"):
            return
        self.last_progress = time.time()
        content = (j.get("message") or {}).get("content")
        if not isinstance(content, list):
            return
        for c in content:
            kind = c.get("type")
            if (kind == "text" and t == "assistant" and (j.get("message") or {}).get("model") == "<synthetic>"
                    and LIMIT_TEXT.search(c.get("text") or "")):
                self.quota_hit = True       # mensaje sintético del CLI: "You've hit your … limit"
            elif kind == "tool_use" and c.get("name") in ("Bash", "bash"):
                cmd = (c.get("input") or {}).get("command") or ""
                if TEST_CMD.search(cmd):
                    self.pending[c.get("id")] = cmd
            elif kind == "tool_result" and c.get("tool_use_id") in self.pending:
                self.pending.pop(c["tool_use_id"], None)
                out = c.get("content")
                out = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
                if CUT.search(out[-600:] or ""):
                    self.cuts += 1

    def verdict(self):
        """None | 'cuota agotada' | 'bucle de pruebas' | 'atascada sin avance real'."""
        self.poll()
        if self.quota_hit:
            return "cuota agotada"
        if self.cuts >= LOOP_KILLS:
            return "bucle de pruebas"
        if time.time() - self.last_progress > REAL_STALL_SECONDS:
            return "atascada sin avance real"
        return None

    def usage(self):
        """Última lectura de cuota vista en el log: {five_hour, seven_day, resets_at, status}; ausente → None."""
        self.poll()
        return dict(self._usage)

    def quota_wait(self):
        if self.quota_until and self.quota_until > time.time():
            return min(QUOTA_MAX_WAIT, int(self.quota_until - time.time()) + 60)
        return QUOTA_DEFAULT_WAIT


def hint_for(reason):
    return {"bucle de pruebas": LOOP_HINT, "atascada sin avance real": STALL_HINT}.get(reason, "")
