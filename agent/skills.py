"""Cuentas de Claude para los procesos tipo skill (`argv[0] == "claude"`). Solo stdlib.

Se engancha en `Worker.prepare_process` (por omisión el Worker delega aquí, ver `prepare_skill_process`):

1. Un proceso que no sea `claude` no usa cuenta (`ProcessPrep()` vacío).
2. `claude` se busca en el `PATH` del entorno limpio del agente; si no está, el trabajo falla con «claude no encontrado»
   (sin rutas ni variables). Se comprueba antes de pedir cuenta, para no gastar una elección de Factory.
3. `accounts.pick_one(api, purpose=<processCode>)`; sin cuenta el trabajo falla con el `reason` de Factory, sin lanzar nada.
4. Con cuenta: `env_for(account)` solo para ese proceso y el token al `Redactor`.
5. Durante la ejecución se leen las líneas de salida (JSON `rate_limit_event`, mensaje de límite agotado) y al terminar se
   llama `api.report_usage(accountId, five_hour, seven_day, resets_at)` con el último uso visto y, si hubo límite,
   `api.limit_hit(accountId, resets_at)`. Mismo criterio que `tasks/_scripts/queue_guard.py`: estado que no empieza por
   `allowed` = límite; `resetsAt` llega como epoch o ISO y se envía en ISO; uso fuera de 0..1 se recorta.
"""
import json
import logging
import re
import shutil
import threading
from datetime import datetime, timezone

from . import accounts, runner
from . import api as api_mod
from .api import ApiError

log = logging.getLogger("agent.skills")

SKILL_COMMAND = "claude"
NOT_FOUND = "claude no encontrado"
# Mismo texto que `queue_guard.LIMIT_TEXT`.
LIMIT_TEXT = re.compile(r"hit your .{0,40}limit|monthly spend limit|usage limit reached|límite de uso", re.I)


def is_skill(argv):
    return bool(argv) and argv[0] == SKILL_COMMAND


def _unit(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return min(1.0, max(0.0, float(value)))


def _iso(value):
    """Epoch (s o ms) o texto ISO -> texto ISO UTC; otra cosa -> None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            return None
    return value if isinstance(value, str) and value else None


class UsageWatcher:
    """Mira las líneas de salida de UN proceso y recuerda el último `rate_limit_event` y si hubo límite agotado."""

    def __init__(self):
        self._lock = threading.Lock()
        self.five_hour = None
        self.seven_day = None
        self.resets_at = None
        self.status = None
        self.limited = False

    def feed(self, line):
        if not isinstance(line, str):
            return
        text = line.strip()
        if text.startswith("{"):
            try:
                event = json.loads(text)
            except ValueError:
                return
            if isinstance(event, dict):
                self._event(event)
        elif LIMIT_TEXT.search(text):
            with self._lock:
                self.limited = True

    def _event(self, event):
        kind = event.get("type")
        if kind == "rate_limit_event":
            info = event.get("rate_limit_info") if isinstance(event.get("rate_limit_info"), dict) else {}
            windows = info.get("unifiedWindows") if isinstance(info.get("unifiedWindows"), dict) else {}
            five = windows.get("five_hour") if isinstance(windows.get("five_hour"), dict) else {}
            seven = windows.get("seven_day") if isinstance(windows.get("seven_day"), dict) else {}
            status = info.get("status", "allowed")
            with self._lock:
                self.five_hour = _unit(five.get("utilization"))
                self.seven_day = _unit(seven.get("utilization"))
                self.resets_at = _iso(info.get("resetsAt")) or _iso(five.get("resetsAt"))
                self.status = status
                if not str(status).startswith("allowed"):
                    self.limited = True
        elif kind in ("assistant", "result"):
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            texts = []
            if kind == "result" and event.get("is_error") and isinstance(event.get("result"), str):
                texts.append(event["result"])
            elif kind == "assistant" and message.get("model") == "<synthetic>" and isinstance(message.get("content"), list):
                texts = [c.get("text") for c in message["content"] if isinstance(c, dict) and isinstance(c.get("text"), str)]
            if any(LIMIT_TEXT.search(t) for t in texts):
                with self._lock:
                    self.limited = True

    def snapshot(self):
        with self._lock:
            return {"five_hour": self.five_hour, "seven_day": self.seven_day, "resets_at": self.resets_at,
                    "limited": self.limited}


def _report(api, account_id, watcher):
    snap = watcher.snapshot()
    if snap["five_hour"] is not None:
        try:
            api.report_usage(account_id, snap["five_hour"], snap["seven_day"], snap["resets_at"])
        except ApiError as exc:
            log.warning("no se pudo reportar el uso de la cuenta (%s)", exc.code)
    if snap["limited"]:
        try:
            api.limit_hit(account_id, snap["resets_at"])
        except ApiError as exc:
            log.warning("no se pudo avisar el límite de la cuenta (%s)", exc.code)


def _job_model(argv, payload):
    """Modelo del trabajo: el valor que sigue a `--model` en `argv` o `payload["model"]` (solo si es válido)."""
    candidates = []
    if "--model" in argv:
        i = argv.index("--model")
        if i + 1 < len(argv):
            candidates.append(argv[i + 1])
    candidates.append(payload.get("model"))
    for value in candidates:
        if isinstance(value, str) and api_mod.MODEL_PATTERN.match(value):
            return value
    return None


def prepare_skill_process(worker, job, argv):
    """`ProcessPrep` para `argv`; lanza `JobFailed` si es un proceso skill y no se puede lanzar."""
    from .worker import JobFailed, ProcessPrep  # import tardío: worker importa este módulo por su gancho
    if not is_skill(argv):
        return ProcessPrep()
    path = (getattr(worker.runner, "build_env", runner.build_env)()).get("PATH")
    if not shutil.which(SKILL_COMMAND, path=path):
        raise JobFailed(NOT_FOUND)
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    purpose = payload.get("processCode") if isinstance(payload.get("processCode"), str) else None
    try:
        picked = accounts.pick_one(worker.api, purpose, model=_job_model(argv, payload))
    except ApiError as exc:
        raise JobFailed(f"no se pudo elegir una cuenta de Claude ({exc.code})")
    account = picked.account
    if account is None:
        message = f"sin cuenta de Claude disponible: {picked.reason}"
        if picked.resets_at:
            message += f" (se libera {picked.resets_at})"
        raise JobFailed(message)
    watcher = UsageWatcher()
    account_id = account["id"]
    return ProcessPrep(env=accounts.env_for(account), secrets=(account.get("token"),), on_line=watcher.feed,
                       on_finish=lambda _result: _report(worker.api, account_id, watcher))
