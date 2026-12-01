"""Ejecutor genérico de conversaciones con Claude (compartido por `chat.py` y `split.py`).

Reúne lo que no depende del tipo de trabajo: resolución del modelo, argv de Claude (solo lectura, nunca
`--dangerously-skip-permissions`), lectura del evento final de stream-json y la ejecución con vigilante de tiempo y
cancelación, redactor de secretos y registro del proceso. El procesamiento del resultado lo aporta quien llama (`parse`).
Solo stdlib.
"""
import json
import logging
import re
import threading
import time

from . import procs
from .runner import SpawnError
from .worker import Outcome

log = logging.getLogger("agent.conversation")

DEFAULT_MODEL = "sonnet"
MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")
FORBIDDEN_FLAG = "--dangerously-skip-permissions"
CHAT_TIMEOUT_SECONDS = 600
WATCH_POLL_SECONDS = 0.2
TIMEOUT_MESSAGE = "la conversación superó el tiempo máximo"


def valid_model(value):
    return isinstance(value, str) and MODEL_PATTERN.match(value) is not None


def resolve_model(payload, config):
    """Modelo del trabajo si es válido; si no, el de la configuración del agente."""
    model = payload.get("model") if isinstance(payload, dict) else None
    if valid_model(model):
        return model
    default = getattr(config, "default_model", None)
    return default if valid_model(default) else DEFAULT_MODEL


def build_argv(prompt, *, model, allowed_tools, disallowed_tools, extra_dirs=(), partial=False):
    """Claude en solo lectura. Lanza `ValueError` si algo pide `--dangerously-skip-permissions`."""
    if not valid_model(model):
        raise ValueError("modelo inválido")
    values = [prompt, *allowed_tools, *disallowed_tools, *extra_dirs]
    if any(isinstance(v, str) and FORBIDDEN_FLAG in v for v in values) or FORBIDDEN_FLAG in (model,):
        raise ValueError(f"{FORBIDDEN_FLAG} no está permitido")
    add_dirs = ["--add-dir", *extra_dirs] if extra_dirs else []
    partial_flag = ["--include-partial-messages"] if partial else []
    return ["claude", "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose", *partial_flag, *add_dirs,
            "--allowedTools", *allowed_tools, "--disallowedTools", *disallowed_tools]


def final_text(line):
    """Texto de un evento stream-json `{"type":"result","result":"..."}`; None si la línea es otra cosa."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if not isinstance(event, dict) or event.get("type") != "result":
        return None
    if event.get("is_error"):
        return ""
    return event["result"] if isinstance(event.get("result"), str) else ""


def echoes_prompt(line, prompt):
    """La línea contiene el inicio del prompt (en crudo o escapado como JSON): no se registra."""
    head = prompt[:120]
    if not head:
        return False
    return head in line or any(json.dumps(head, ensure_ascii=a)[1:-1] in line for a in (True, False))


def run(worker, ctx, argv, prompt, cwd, prep, parse, timeout=None, extra_stop=None):
    """Ejecuta Claude y devuelve un `Outcome`; `parse(texto_final|None) -> Outcome` procesa el resultado.

    `extra_stop` (opcional, `threading.Event`): si se activa, se detiene el proceso y se entrega lo obtenido a `parse`."""
    cfg = ctx.config
    limit = CHAT_TIMEOUT_SECONDS if timeout is None else timeout
    stop = threading.Event()
    done = threading.Event()
    timed_out = threading.Event()
    result_text = []

    def watch():
        deadline = time.monotonic() + limit
        while not done.is_set():
            if ctx.cancel_event.is_set() or (extra_stop is not None and extra_stop.is_set()):
                stop.set()
                return
            if time.monotonic() >= deadline:
                timed_out.set()
                stop.set()
                return
            done.wait(WATCH_POLL_SECONDS)

    def on_line(text):
        clean = ctx.redactor.clean(text)
        final = final_text(clean)
        if final is not None:
            result_text.append(final)
        if not echoes_prompt(clean, prompt):
            ctx.log(clean)
        if prep.on_line is not None:
            try:
                prep.on_line(clean)
            except Exception:
                log.exception("trabajo %s: falló on_line", ctx.id)

    def on_start(pgid):
        procs.register(cfg.state_dir, ctx.id, pgid)

    watcher = threading.Thread(target=watch, name=f"chat-{ctx.id}-watch", daemon=True)
    watcher.start()
    result = None
    try:
        result = worker.runner.run(argv, cwd, prep.env, cfg.limits, on_line, stop, on_start=on_start,
                                   limit_mode=worker.limit_mode, kill_after=worker.kill_after)
    except SpawnError as exc:
        return Outcome.fail(f"no se pudo lanzar el proceso: {exc}")
    finally:
        done.set()
        watcher.join(timeout=5)
        try:
            procs.unregister(cfg.state_dir, ctx.id)
        except OSError:
            log.exception("trabajo %s: no se pudo borrar el registro del proceso", ctx.id)
        if prep.on_finish is not None:
            try:
                prep.on_finish(result)
            except Exception:
                log.exception("trabajo %s: falló on_finish", ctx.id)

    if timed_out.is_set():
        return Outcome.fail(TIMEOUT_MESSAGE)
    if extra_stop is not None and extra_stop.is_set() and not ctx.cancel_event.is_set():
        return parse(result_text[-1] if result_text else None)
    if result.get("cancelled") or ctx.cancel_event.is_set():
        return Outcome.cancel()
    if result.get("exit_code") != 0:
        return Outcome.fail(f"el proceso terminó con código {result.get('exit_code')}")
    return parse(result_text[-1] if result_text else None)
