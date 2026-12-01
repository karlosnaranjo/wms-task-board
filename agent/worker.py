"""Bucle de trabajos del agente: reclama, ejecuta en hilos y reporta (latido, registros, cancelación, cierre).

Uso: `Worker(config, api, redactor).run_forever(stop_event)`. Solo stdlib.

Piezas estables (las usan las tareas siguientes):
- `HANDLERS`: `{kind: handler}`. Un manejador es `handler(worker, ctx) -> Outcome | None` (None = `succeeded` sin result).
  Corre en el hilo del trabajo; puede lanzar `JobFailed(mensaje)` o cualquier excepción (el trabajo se cierra `failed`).
  `run_queue` y `control_queue` traen `handle_not_implemented` (cierra `failed` «tipo no implementado»): `agent/queues.py`
  los reemplaza con `HANDLERS["run_queue"] = ...`. Los tipos que no están en `HANDLERS` también cierran `failed`.
- `JobContext` (`ctx`): `job`, `id`, `kind`, `project_id`, `payload`, `cancel_event` (se activa con `cancelRequested`,
  con la parada del agente o si el servidor ya no reconoce el trabajo), `cancel_reason`, `api`, `config`, `redactor`,
  `log(mensaje, level="info")` (a lotes, redactado, ≤4000 caracteres), `note(respuesta)` (toda respuesta con
  `cancelRequested` activa el evento; úsalo con las respuestas de llamadas propias).
- `Outcome.ok(result=None)`, `Outcome.fail(mensaje)`, `Outcome.cancel()`.
- Punto de extensión de cuentas de Claude (TASK-8): `Worker.prepare_process(job, argv)` devuelve un `ProcessPrep`
  (o un diccionario con las mismas claves): `env` (variables extra para el proceso; por omisión `{}`), `secrets` (textos que
  se registran en el redactor antes de lanzar; por omisión `()`) y `on_finish(result)` opcional (se llama al terminar el
  proceso con el diccionario de `runner.run`, también si falló o se canceló; sus excepciones se registran y se ignoran).
  `on_line(texto)` opcional recibe cada línea de salida ya redactada. Por omisión delega en `agent.skills` (cuenta de Claude
  para los procesos `claude`). Se puede sobrescribir en una subclase o asignando `worker.prepare_process = funcion(job, argv)`.
- Cierre por parada del agente: se envía `cancelled`; si el servidor lo rechaza (no hubo solicitud de cancelación) se cierra
  `failed` con «agente detenido».
"""
import collections
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import procs, runner
from .api import ApiError
from .runner import CwdError, HeavySlots, ProjectLock, SpawnError

log = logging.getLogger("agent.worker")

KINDS = ("run_queue", "control_queue", "run_process")
HEARTBEAT_SECONDS = 30
LOG_FLUSH_SECONDS = 2
LOG_BATCH_MAX = 200
MAX_MESSAGE_CHARS = 4000
MAX_ERROR_CHARS = 2000
MAX_RESULT_BYTES = 20 * 1024
MAX_PENDING_LINES = 5000  # tope de líneas retenidas si el servidor no responde
TAIL_LINES = 40
JOIN_SECONDS = 30


class JobFailed(Exception):
    """Un manejador la lanza para cerrar el trabajo `failed` con un mensaje claro."""


@dataclass
class Outcome:
    status: str  # succeeded | failed | cancelled
    result: dict = None
    error: str = None

    @classmethod
    def ok(cls, result=None):
        return cls("succeeded", result=result)

    @classmethod
    def fail(cls, message):
        return cls("failed", error=message)

    @classmethod
    def cancel(cls):
        return cls("cancelled")


@dataclass
class ProcessPrep:
    env: dict = field(default_factory=dict)
    secrets: tuple = ()
    on_finish: object = None
    on_line: object = None  # on_line(texto ya redactado) por cada línea de salida; sus excepciones se ignoran


def _iso_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class JobContext:
    """Estado de un trabajo en marcha: registros por lotes, latido y cancelación."""

    def __init__(self, worker, job):
        self.worker = worker
        self.job = job
        self.id = job["id"]
        self.kind = job.get("kind")
        self.project_id = job.get("projectId")
        self.payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
        self.api = worker.api
        self.config = worker.config
        self.redactor = worker.redactor
        self.cancel_event = threading.Event()
        self.cancel_reason = None  # 'server' | 'shutdown' | 'lost'
        self.lost = False
        self._lines = collections.deque()
        self._lock = threading.RLock()
        self._last_flush = time.monotonic()
        self._last_beat = time.monotonic()
        self._ticker_stop = threading.Event()
        self._ticker = None

    # -- cancelación ----------------------------------------------------
    def cancel(self, reason):
        if self.cancel_reason is None:
            self.cancel_reason = reason
        self.cancel_event.set()

    def note(self, response):
        """Toda respuesta del servidor puede traer `cancelRequested`."""
        if isinstance(response, dict) and response.get("cancelRequested"):
            self.cancel("server")
        return response

    def _api_failed(self, exc, what):
        if exc.status in (404, 409):  # el servidor ya no considera vivo este trabajo (lease vencido, cancelado...)
            if not self.lost:
                log.warning("trabajo %s: el servidor rechazó %s (%s); se cancela", self.id, what, exc.code)
            self.lost = True
            self.cancel("lost")
        else:
            log.warning("trabajo %s: falló %s: %s", self.id, what, exc.code)

    # -- registros ------------------------------------------------------
    def log(self, message, level="info"):
        text = self.redactor.clean(message if isinstance(message, str) else str(message))
        text = text[:MAX_MESSAGE_CHARS]
        if not text.strip():
            return
        with self._lock:
            self._lines.append({"level": level, "message": text, "at": _iso_now()})
            while len(self._lines) > MAX_PENDING_LINES:
                self._lines.popleft()
            full = len(self._lines) >= self.worker.log_batch_max
        if full:
            self.flush()

    def flush(self):
        """Envía los registros pendientes en lotes de ≤ `log_batch_max` líneas (en orden)."""
        with self._lock:
            while self._lines:
                batch = [self._lines.popleft() for _ in range(min(len(self._lines), self.worker.log_batch_max))]
                try:
                    self.note(self.api.send_logs(self.id, batch))
                except ApiError as exc:
                    if exc.status in (404, 409, 400):
                        self._api_failed(exc, "el envío de registros")  # lote inválido o trabajo cerrado: se descarta
                    else:
                        self._lines.extendleft(reversed(batch))  # red caída: se reintenta en el próximo turno
                        self._api_failed(exc, "el envío de registros")
                        break
            self._last_flush = time.monotonic()

    # -- latido ---------------------------------------------------------
    def heartbeat(self):
        try:
            self.note(self.api.report_status(self.id, "running"))
        except ApiError as exc:
            self._api_failed(exc, "el latido")
        self._last_beat = time.monotonic()

    def _tick_loop(self):
        w = self.worker
        step = max(0.01, min(w.log_flush_seconds, w.heartbeat_seconds, 0.5))
        while not self._ticker_stop.wait(step):
            try:
                now = time.monotonic()
                if now - self._last_flush >= w.log_flush_seconds:
                    self.flush()
                if now - self._last_beat >= w.heartbeat_seconds:
                    self.heartbeat()
            except Exception:  # el hilo auxiliar nunca debe morir en silencio
                log.exception("trabajo %s: error en el hilo de latido", self.id)

    def start_ticker(self):
        self._ticker = threading.Thread(target=self._tick_loop, name=f"job-{self.id}-tick", daemon=True)
        self._ticker.start()

    def stop_ticker(self):
        self._ticker_stop.set()
        if self._ticker is not None:
            self._ticker.join(timeout=JOIN_SECONDS)
        self.flush()


# -- manejadores --------------------------------------------------------------
def handle_not_implemented(worker, ctx):
    return Outcome.fail("tipo no implementado")


def _fit_result(result):
    """Recorta `result.detail` hasta que el JSON quepa en `MAX_RESULT_BYTES`."""
    if result is None:
        return None

    def size(r):
        return len(json.dumps(r, ensure_ascii=False).encode("utf-8"))

    result = dict(result)
    while size(result) > MAX_RESULT_BYTES:
        detail = result.get("detail") or ""
        if not detail:
            result["resultLine"] = (result.get("resultLine") or "")[:500]
            if size(result) > MAX_RESULT_BYTES:
                return {"resultLine": None, "detail": None}
            break
        result["detail"] = detail[len(detail) // 4:] if len(detail) > 200 else ""
    return result


def _tail_text(lines, limit):
    text = "\n".join(lines)
    return text[-limit:] if len(text) > limit else text


def handle_run_process(worker, ctx):
    api, cfg = ctx.api, ctx.config
    try:
        proc = api.get_process(ctx.id)
    except ApiError as exc:
        ctx._api_failed(exc, "la consulta del comando")
        return Outcome.fail(f"no se pudo obtener el comando del proceso ({exc.code})")
    argv = proc.get("argv") if isinstance(proc, dict) else None
    code = (proc.get("code") if isinstance(proc, dict) else None) or ctx.payload.get("processCode")
    from . import chat  # import tardío: chat importa este módulo
    if argv is None:
        from . import chat_session
        if chat_session.is_chat_session_job(code, ctx.payload):
            return chat_session.handle(worker, ctx)
        if chat.is_analysis_job(code, ctx.payload):
            return chat.handle(worker, ctx)
        if code == "split_card":
            from . import split
            return split.handle(worker, ctx)
        return Outcome.fail("proceso nativo no se ejecuta en el agente")
    if chat.has_conversation(ctx.payload):
        return Outcome.fail("el proceso configurado no soporta conversación")
    workspace = cfg.workspaces.get(ctx.project_id)
    if workspace is None:
        return Outcome.fail("workspace no configurado")
    try:
        cwd = runner.resolve_cwd(workspace.path, proc.get("workdir"))
    except CwdError as exc:
        return Outcome.fail(f"carpeta de trabajo inválida: {exc}")

    prep = worker.prep_for(ctx.job, argv)
    for secret in prep.secrets:
        ctx.redactor.add(secret)

    heavy = code in cfg.heavy_process_codes
    heavy_lock = HeavySlots.from_config(cfg.heavy_slots) if heavy else None
    project_lock = ProjectLock(cfg.state_dir, ctx.project_id) if heavy and ctx.project_id else None

    tail = collections.deque(maxlen=TAIL_LINES)

    def on_line(text):
        clean = ctx.redactor.clean(text)
        tail.append(clean)
        ctx.log(clean)
        if prep.on_line is not None:
            try:
                prep.on_line(clean)
            except Exception:
                log.exception("trabajo %s: falló on_line", ctx.id)

    started = threading.Event()
    notice = None

    def on_start(pgid):
        started.set()
        procs.register(cfg.state_dir, ctx.id, pgid)

    if heavy:
        def announce():
            if not started.is_set() and not ctx.cancel_event.is_set():
                ctx.log("esperando cupo para ejecutar el proceso pesado")
        notice = threading.Timer(worker.lock_notice_seconds, announce)
        notice.daemon = True
        notice.start()

    result = None
    try:
        result = worker.runner.run(
            argv, cwd, prep.env, cfg.limits, on_line, ctx.cancel_event, heavy_lock=heavy_lock,
            project_lock=project_lock, on_start=on_start, limit_mode=worker.limit_mode, kill_after=worker.kill_after)
    except SpawnError as exc:
        return Outcome.fail(f"no se pudo lanzar el proceso: {exc}")
    finally:
        if notice is not None:
            notice.cancel()
        try:
            procs.unregister(cfg.state_dir, ctx.id)
        except OSError:
            log.exception("trabajo %s: no se pudo borrar el registro del proceso", ctx.id)
        if prep.on_finish is not None:
            try:
                prep.on_finish(result)
            except Exception:
                log.exception("trabajo %s: falló on_finish", ctx.id)

    if result.get("cancelled"):
        return Outcome.cancel()
    line = result.get("result_line")
    if result.get("exit_code") == 0:
        return Outcome.ok({"resultLine": line, "detail": _tail_text(tail, 12000)})
    reason = f"el proceso terminó con código {result.get('exit_code')}"
    if line:
        reason += f": {line}"
    elif tail:
        reason += f": {_tail_text(list(tail)[-5:], 600)}"
    return Outcome.fail(reason)


HANDLERS = {
    "run_queue": handle_not_implemented,
    "control_queue": handle_not_implemented,
    "run_process": handle_run_process,
}


# -- agente ---------------------------------------------------------------------
class Worker:
    def __init__(self, config, api, redactor, runner=runner, heartbeat_seconds=HEARTBEAT_SECONDS,
                 log_flush_seconds=LOG_FLUSH_SECONDS, log_batch_max=LOG_BATCH_MAX, limit_mode=None,
                 kill_after=runner.KILL_AFTER, lock_notice_seconds=1.0, handlers=None):
        self.config = config
        self.api = api
        self.redactor = redactor
        self.runner = runner
        self.heartbeat_seconds = heartbeat_seconds
        self.log_flush_seconds = log_flush_seconds
        self.log_batch_max = min(log_batch_max, LOG_BATCH_MAX)
        self.kill_after = kill_after
        self.lock_notice_seconds = lock_notice_seconds
        self.handlers = handlers if handlers is not None else HANDLERS  # mismo dict: registrar en HANDLERS sirve
        self._limit_mode = limit_mode
        self._limit_lock = threading.Lock()
        self._active = {}  # jobId -> (JobContext, Thread)
        self._active_lock = threading.Lock()

    # -- extensión ------------------------------------------------------
    def prepare_process(self, job, argv):
        """Gancho de TASK-8 (ver docstring del módulo). Por omisión: cuenta de Claude para procesos `claude`
        (`agent.skills`) y nada para los demás."""
        from . import skills
        return skills.prepare_skill_process(self, job, argv)

    def prep_for(self, job, argv):
        prep = self.prepare_process(job, argv)
        if isinstance(prep, dict):
            prep = ProcessPrep(env=dict(prep.get("env") or {}), secrets=tuple(prep.get("secrets") or ()),
                               on_finish=prep.get("on_finish"), on_line=prep.get("on_line"))
        elif prep is None:
            prep = ProcessPrep()
        return prep

    @property
    def limit_mode(self):
        with self._limit_lock:
            if self._limit_mode is None:
                self._limit_mode = self.runner.detect_limit_mode()
            return self._limit_mode

    @property
    def active_count(self):
        with self._active_lock:
            return len(self._active)

    # -- bucle ----------------------------------------------------------
    def run_forever(self, stop_event):
        poll = max(0.01, float(self.config.poll_seconds))
        try:
            while not stop_event.is_set():
                claimed = False
                if self.active_count < self.config.max_concurrent:
                    try:
                        resp = self.api.claim(list(KINDS))
                        job = resp.get("job") if isinstance(resp, dict) else None
                        if job and job.get("id"):
                            self._start(job)
                            claimed = True
                    except ApiError as exc:
                        log.warning("no se pudo reclamar un trabajo: %s", exc.code)
                    except Exception:
                        log.exception("error inesperado al reclamar")
                if not claimed:
                    stop_event.wait(poll)
        finally:
            self._shutdown()

    def _start(self, job):
        ctx = JobContext(self, job)
        thread = threading.Thread(target=self._run_job, args=(ctx,), name=f"job-{ctx.id}", daemon=True)
        with self._active_lock:
            self._active[ctx.id] = (ctx, thread)
        thread.start()

    def _shutdown(self):
        with self._active_lock:
            items = list(self._active.values())
        for ctx, _ in items:
            ctx.cancel("shutdown")
        deadline = time.monotonic() + JOIN_SECONDS + self.kill_after
        for _, thread in items:
            thread.join(timeout=max(0.1, deadline - time.monotonic()))

    # -- un trabajo -----------------------------------------------------
    def _run_job(self, ctx):
        outcome = None
        try:
            try:
                ctx.note(self.api.report_status(ctx.id, "running"))
            except ApiError as exc:
                ctx._api_failed(exc, "el inicio")
                if ctx.lost:
                    return
                outcome = Outcome.fail(f"no se pudo iniciar el trabajo ({exc.code})")
            if outcome is None:
                ctx._last_beat = time.monotonic()
                ctx.start_ticker()
                outcome = self._dispatch(ctx)
        except BaseException as exc:  # nunca debe tumbar al agente
            log.exception("trabajo %s: excepción no controlada", ctx.id)
            outcome = Outcome.fail(f"error interno del agente: {type(exc).__name__}: {exc}")
        finally:
            try:
                self._finish(ctx, outcome or Outcome.fail("error interno del agente"))
            except BaseException:
                log.exception("trabajo %s: no se pudo cerrar", ctx.id)
            finally:
                with self._active_lock:
                    self._active.pop(ctx.id, None)

    def _dispatch(self, ctx):
        handler = self.handlers.get(ctx.kind)
        if handler is None:
            return Outcome.fail(f"tipo de trabajo desconocido: {ctx.kind}")
        try:
            outcome = handler(self, ctx)
        except JobFailed as exc:
            return Outcome.fail(str(exc) or "el trabajo falló")
        except Exception as exc:
            log.exception("trabajo %s: el manejador lanzó una excepción", ctx.id)
            return Outcome.fail(f"error interno del agente: {type(exc).__name__}: {exc}")
        if outcome is None:
            return Outcome.ok()
        if not isinstance(outcome, Outcome):
            return Outcome.fail("el manejador devolvió un resultado inválido")
        return outcome

    def _finish(self, ctx, outcome):
        ctx.stop_ticker()
        if ctx.lost:  # el servidor ya no lo reconoce: un último intento sin reintentos de lógica
            log.warning("trabajo %s: perdido en el servidor; no se reporta cierre", ctx.id)
            return
        status = outcome.status
        if status == "failed":
            message = self.redactor.clean(outcome.error or "error desconocido")[:MAX_ERROR_CHARS] or "error desconocido"
            self._report(ctx, "failed", error_message=message)
        elif status == "cancelled":
            try:
                self.api.report_status(ctx.id, "cancelled")
            except ApiError as exc:
                if exc.status == 409 and ctx.cancel_reason == "shutdown":
                    self._report(ctx, "failed", error_message="agente detenido")
                else:
                    log.warning("trabajo %s: no se pudo cerrar cancelled: %s", ctx.id, exc.code)
        else:
            self._report(ctx, "succeeded", result=_fit_result(outcome.result))

    def _report(self, ctx, status, result=None, error_message=None):
        try:
            self.api.report_status(ctx.id, status, result=result, error_message=error_message)
        except ApiError as exc:
            log.warning("trabajo %s: no se pudo cerrar %s: %s", ctx.id, status, exc.code)
