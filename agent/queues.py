"""Puente de colas del agente: trabajos `run_queue` (lanzan el ejecutor de colas) y `control_queue` (le dan órdenes).

Registro: este módulo NO se registra al importarse (cambiaría el `HANDLERS` global de `agent.worker` en todo el proceso,
también en las pruebas). La entrada del agente llama una vez `agent.queues.register()` (o `register(handlers)` sobre el
diccionario que use el `Worker`), que pone `handle_run_queue` y `handle_control_queue` en `HANDLERS`.

`handle_run_queue(worker, ctx)`:
  1. `api.get_queue_run(job)` -> `{queueId, name, projectId, parallel, queueJson, command}`; carpeta = `workspaces[projectId]`.
  2. Escribe `queueJson` en `tasks/_queues/<name>.json` (nombre validado) y arma el comando del maestro (`kind=script`;
     `{queue}` se sustituye por la ruta de la cola relativa a la carpeta de trabajo del comando; `--max-parallel` y
     `--accounts` solo si `runnerFeatures` del proyecto los declara).
  3. Cuentas (si `accounts` está declarado): todas las que entrega Factory (`accounts.pick_all`). Archivo temporal 0600
     SIN tokens (`token_env = FACTORY_ACC_<n>`); los tokens solo viajan en el entorno del proceso de la cola.
  4. Mientras el ejecutor vive, cada ciclo (el intervalo del latido, tope 20 s) reporta `queue-status` con `pid` y
     `pidAlive`, reenvía `usage` y avisa `limit_hit` una vez por pausa de cuota. Sin `status` en `runnerFeatures` el estado
     se sintetiza (`running` y, al terminar, `done`/`failed`/`cancelled`).
  5. La cancelación del trabajo termina el grupo de procesos con `runner.run` (SIGTERM y luego SIGKILL).
`handle_control_queue(worker, ctx)`: escribe `tasks/_queues/<name>.control.json` con `seq` creciente, de forma atómica.
El nombre de la cola sale de `payload.name` o del registro `<state_dir>/queues/<queueId>.json` que deja `run_queue`.
"""
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone

from agent import accounts as accounts_mod
from agent import block_codes
from agent import procs
from agent.api import ApiError
from agent.runner import CwdError, SpawnError, resolve_cwd
from agent.worker import HANDLERS, Outcome

log = logging.getLogger("agent.queues")

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MARKER_RE = re.compile(r"\{[^{}]*\}")
QUEUE_DIR = ("tasks", "_queues")
MAX_REPORT_SECONDS = 20.0
ACCOUNT_ENV_PREFIX = "FACTORY_ACC_"
CONTROL_COMMANDS = ("pause", "resume", "cancel")
RUN_STATES = ("queued", "running", "paused", "done", "failed", "cancelled")
_CONTROL_LOCK = threading.Lock()


# -- utilidades de archivos -------------------------------------------------------
def _write_json_atomic(path, data, mode=0o600):
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=directory)
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def queues_dir(workspace_path, create=False):
    """`<proyecto>/tasks/_queues`, confinado al proyecto (un enlace que escapa lanza `CwdError`)."""
    current = ""
    for part in QUEUE_DIR:
        current = os.path.join(current, part) if current else part
        full = os.path.join(workspace_path, current)
        if not os.path.isdir(full):
            if not create:
                raise CwdError("la carpeta tasks/_queues no existe")
            os.mkdir(full)
        resolve_cwd(workspace_path, current)  # confina (realpath dentro del proyecto)
    return os.path.join(workspace_path, *QUEUE_DIR)


def _registry_path(state_dir, queue_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(queue_id))[:60]
    digest = hashlib.sha1(str(queue_id).encode("utf-8")).hexdigest()[:8]
    return os.path.join(state_dir, "queues", f"{safe}-{digest}.json")


def remember_queue(state_dir, queue_id, name, project_id):
    path = _registry_path(state_dir, queue_id)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    _write_json_atomic(path, {"queueId": queue_id, "name": name, "projectId": project_id})


def recall_queue(state_dir, queue_id):
    data = _read_json(_registry_path(state_dir, queue_id))
    if isinstance(data, dict) and NAME_RE.match(str(data.get("name") or "")):
        return data
    return None


# -- comando ------------------------------------------------------------------------
RELAUNCH_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_RELAUNCH_FEATURE = {"card": "only", "stages": "stages", "sizeGate": "size-gate", "hint": "hint"}


def _relaunch_dict(relaunch):
    return relaunch if isinstance(relaunch, dict) else None


def relaunch_env(relaunch, features):
    """Variables de entorno del relanzado que el ejecutor declara soportar (`hint` solo viaja por entorno)."""
    relaunch, env = _relaunch_dict(relaunch), {}
    if not relaunch:
        return env
    size_gate = relaunch.get("sizeGate")
    if "size-gate" in features and isinstance(size_gate, int) and not isinstance(size_gate, bool):
        env["QUEUE_SIZE_GATE"] = str(size_gate)
    hint = relaunch.get("hint")
    if "hint" in features and isinstance(hint, str) and hint:
        env["QUEUE_HINT"] = hint
    return env


def ignored_relaunch_params(relaunch, features):
    """Pares `(parametro, feature)` pedidos en el relanzado que el ejecutor no declara (para avisar)."""
    relaunch = _relaunch_dict(relaunch)
    if not relaunch:
        return []
    return [(param, feat) for param, feat in _RELAUNCH_FEATURE.items()
            if relaunch.get(param) not in (None, "", []) and feat not in features]


def build_argv(command, queue_arg, features, parallel, accounts_file, relaunch=None):
    """Tokens del comando del maestro. Lanza `ValueError` con un mensaje claro si no vale para el agente."""
    if not isinstance(command, dict) or not command:
        raise ValueError("el proyecto no tiene un proceso maestro configurado para las colas")
    kind, value = command.get("kind"), command.get("value")
    if kind != "script":
        raise ValueError(f"el comando del maestro es de tipo '{kind}': el agente solo ejecuta comandos de tipo script")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("el comando del maestro está vacío")
    argv = [token.replace("{queue}", queue_arg) for token in value.split()]
    for token in value.split():
        if MARKER_RE.search(token.replace("{queue}", "")):
            raise ValueError("el comando del maestro usa un marcador no admitido (solo se admite {queue})")
    if "max-parallel" in features and isinstance(parallel, int) and not isinstance(parallel, bool) and parallel >= 1:
        argv += ["--max-parallel", str(parallel)]
    if accounts_file and "accounts" in features:
        argv += ["--accounts", accounts_file]
    relaunch = _relaunch_dict(relaunch)
    if relaunch:
        card, stages = relaunch.get("card"), relaunch.get("stages")
        if not isinstance(card, str) or not RELAUNCH_TOKEN_RE.match(card):
            raise ValueError("relanzado: tarjeta inválida")
        if stages is not None and (not isinstance(stages, list)
                                   or not all(isinstance(x, str) and RELAUNCH_TOKEN_RE.match(x) for x in stages)):
            raise ValueError("relanzado: etapas inválidas")
        if "only" in features:
            argv += ["--only", card]
        if "stages" in features and stages:
            argv += ["--stages", ",".join(stages)]
    return argv


def write_accounts_file(state_dir, job_id, accounts):
    """Archivo JSON 0600 con `{key, config_dir, token_env, active, position}` por cuenta, SIN tokens.
    Devuelve `(ruta, env_con_tokens, {key: accountId})`."""
    directory = os.path.join(state_dir, "accounts")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    entries, env, key_map = [], {}, {}
    for index, account in enumerate(accounts):
        n = index + 1
        key = str(account["id"])
        config_dir = account.get("configDir")
        entry = {"key": key, "config_dir": accounts_mod.prepare_config_dir(config_dir) if config_dir else "",
                 "active": True, "position": index}
        if account.get("token"):
            entry["token_env"] = f"{ACCOUNT_ENV_PREFIX}{n}"
            env[entry["token_env"]] = str(account["token"])
        entries.append(entry)
        key_map[key] = account["id"]
    fd, path = tempfile.mkstemp(prefix=f"accounts-{re.sub(r'[^A-Za-z0-9_-]', '_', str(job_id))[:40]}-",
                                suffix=".json", dir=directory)
    try:
        os.chmod(path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, ensure_ascii=False)
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return path, env, key_map


# -- registros con prefijo de tarjeta -------------------------------------------------
class CardPrefixer:
    """Antepone `[<clave>] ` a las líneas que empiezan con la clave de una tarjeta de la cola."""

    def __init__(self, keys=()):
        self._lock = threading.Lock()
        self._keys = set()
        self._re = None
        self.update(keys)

    def update(self, keys):
        with self._lock:
            new = {k for k in keys if isinstance(k, str) and k}
            if new <= self._keys:
                return
            self._keys |= new
            ordered = sorted(self._keys, key=len, reverse=True)
            self._re = re.compile("^(?:" + "|".join(re.escape(k) for k in ordered) + r")(?![A-Za-z0-9_-])")

    def apply(self, line):
        with self._lock:
            pattern = self._re
        if pattern is None:
            return line
        match = pattern.match(line)
        return f"[{match.group(0)}] {line}" if match else line


def _card_keys_from_queue(queue_json):
    cards = queue_json.get("cards") if isinstance(queue_json, dict) else None
    keys = []
    for card in cards if isinstance(cards, list) else []:
        if isinstance(card, dict):
            keys.extend(str(card[f]) for f in ("number", "key") if card.get(f))
    return keys


# -- estado ------------------------------------------------------------------------
def _iso_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


class _Reporter:
    """Un ciclo de reporte: lee o sintetiza el estado, lo envía y reenvía uso y límite de cuota."""

    def __init__(self, ctx, name, project_id, status_path, synthetic, key_map, prefixer):
        self.ctx, self.name, self.project_id = ctx, name, project_id
        self.status_path, self.synthetic = status_path, synthetic
        self.key_map, self.prefixer = key_map, prefixer
        self.pid = None
        self.last_status = None
        self.last_usage = {}
        self.last_account = None
        self.quota_sent = False
        self._lock = threading.Lock()

    def _synthetic(self, state):
        return {"schema": 1, "queue": self.name, "project": self.project_id, "pid": self.pid, "heartbeat": _iso_now(),
                "state": state, "stage": None, "stages": [], "cards": [], "usage": None, "attention": []}

    def _read(self):
        data = _read_json(self.status_path)
        if isinstance(data, dict) and data.get("state") in RUN_STATES:
            return data
        return None

    def cycle(self, final_state=None):
        """`final_state` (done|failed|cancelled) solo en el reporte de cierre: `pidAlive` va en False."""
        with self._lock:
            if self.pid is None:
                return
            status = self._synthetic(final_state or "running") if self.synthetic else self._read()
            if status is None and final_state:
                status = self.last_status or self._synthetic(final_state)
            if status is None:
                return  # ausente o corrupto: se omite este ciclo
            status = block_codes.enrich_cards(dict(status, pid=self.pid))
            self.last_status = status
            alive = False if final_state else pid_alive(self.pid)
            try:
                self.ctx.note(self.ctx.api.queue_status(self.ctx.id, {"pid": self.pid, "pidAlive": alive, "status": status}))
            except ApiError as exc:
                self.ctx._api_failed(exc, "el reporte de estado de la cola")
            self._forward(status)

    def _forward(self, status):
        cards = status.get("cards")
        self.prefixer.update(c.get("key") for c in cards if isinstance(c, dict)) if isinstance(cards, list) else None
        usage = status.get("usage") if isinstance(status.get("usage"), dict) else None
        account_id = None
        if usage:
            account_id = self.key_map.get(str(usage.get("account")))
            five = usage.get("five_hour")
            if account_id is not None:
                self.last_account = account_id
                if _number(five):
                    seven = usage.get("seven_day") if _number(usage.get("seven_day")) else None
                    resets = usage.get("resets_at") if isinstance(usage.get("resets_at"), str) else None
                    signature = (five, seven, resets)
                    if self.last_usage.get(account_id) != signature:
                        self.last_usage[account_id] = signature
                        try:
                            self.ctx.api.report_usage(account_id, five, seven, resets)
                        except ApiError as exc:
                            self.ctx._api_failed(exc, "el reporte de uso")
        attention = status.get("attention")
        quota = status.get("state") == "paused" and isinstance(attention, list) and any(
            isinstance(a, dict) and a.get("kind") == "quota" for a in attention)
        if not quota:
            self.quota_sent = False
        elif not self.quota_sent:
            self.quota_sent = True
            target = account_id if account_id is not None else self.last_account
            if target is None:
                self.ctx.log("la cola está en pausa por cuota pero no se sabe qué cuenta", "warn")
                return
            resets = usage.get("resets_at") if usage and isinstance(usage.get("resets_at"), str) else None
            try:
                self.ctx.api.limit_hit(target, resets)
            except ApiError as exc:
                self.ctx._api_failed(exc, "el aviso de límite de cuota")


# -- run_queue ------------------------------------------------------------------------
def handle_run_queue(worker, ctx):
    api, cfg = ctx.api, ctx.config
    try:
        qr = api.get_queue_run(ctx.id)
    except ApiError as exc:
        ctx._api_failed(exc, "la consulta de la cola")
        return Outcome.fail(f"no se pudo obtener la cola ({exc.code})")
    if not isinstance(qr, dict):
        return Outcome.fail("respuesta de cola inválida")
    name = qr.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        return Outcome.fail("nombre de cola inválido (solo letras, números, '_' y '-', máx. 64)")
    project_id = qr.get("projectId") or ctx.project_id
    workspace = cfg.workspaces.get(project_id)
    if workspace is None:
        return Outcome.fail("workspace no configurado")
    features = tuple(workspace.runner_features)
    command = qr.get("command")
    relaunch = _relaunch_dict(qr.get("relaunch"))
    try:
        qdir = queues_dir(workspace.path, create=True)
        cwd = resolve_cwd(workspace.path, (command or {}).get("workdir") if isinstance(command, dict) else None)
    except (CwdError, OSError) as exc:
        return Outcome.fail(f"carpeta de trabajo inválida: {exc}")
    queue_file = os.path.join(qdir, f"{name}.json")
    queue_arg = os.path.relpath(queue_file, cwd)
    try:
        # Se valida el comando antes de tocar el disco (sin cuentas todavía: se vuelve a armar abajo).
        build_argv(command, queue_arg, features, qr.get("parallel"), None, relaunch)
    except ValueError as exc:
        return Outcome.fail(str(exc))
    for param, feat in ignored_relaunch_params(relaunch, features):
        ctx.log(f"el ejecutor del proyecto no declara '{feat}': se ignora {param} del relanzado", "warn")

    picked = None
    if "accounts" in features:
        try:
            model = ctx.payload.get("model") if isinstance(ctx.payload, dict) else None
            picked = accounts_mod.pick_all(api, "queue", model=model) if model else accounts_mod.pick_all(api, "queue")
        except ApiError as exc:
            ctx._api_failed(exc, "la consulta de cuentas")
            return Outcome.fail(f"no se pudieron obtener las cuentas de Claude ({exc.code})")
        if not picked.accounts:
            return Outcome.fail(f"sin cuentas de Claude disponibles: {picked.reason}")
        wanted = (relaunch or {}).get("accountId")
        if wanted is not None:
            chosen = [a for a in picked.accounts if a.get("id") == wanted]
            if not chosen:
                return Outcome.fail("la cuenta pedida no está disponible")
            picked.accounts = chosen
        for account in picked.accounts:
            ctx.redactor.add(account.get("token"))
    else:
        if (relaunch or {}).get("accountId") is not None:
            ctx.log("el ejecutor del proyecto no declara 'accounts': se ignora accountId del relanzado", "warn")
        ctx.log("el proyecto no declara 'accounts': la cola usa la sesión de Claude por defecto del servidor", "warn")

    accounts_file, token_env, key_map = None, {}, {}
    try:
        if picked:
            accounts_file, token_env, key_map = write_accounts_file(cfg.state_dir, ctx.id, picked.accounts)
            ctx.log(f"cuentas de Claude para la cola: {len(picked.accounts)}")
        argv = build_argv(command, queue_arg, features, qr.get("parallel"), accounts_file, relaunch)
        token_env = {**token_env, **relaunch_env(relaunch, features)}
        _write_json_atomic(queue_file, qr.get("queueJson") if qr.get("queueJson") is not None else {}, mode=0o644)
        status_path = os.path.join(qdir, f"{name}.status.json")
        try:
            os.unlink(status_path)  # un estado viejo de otra corrida no debe reportarse como si fuera de esta
        except FileNotFoundError:
            pass
        try:
            remember_queue(cfg.state_dir, qr.get("queueId"), name, project_id)
        except OSError:
            log.exception("trabajo %s: no se pudo registrar la cola para control_queue", ctx.id)
        return _launch(worker, ctx, argv, cwd, token_env, name, project_id, status_path, qr, key_map,
                       synthetic="status" not in features)
    finally:
        if accounts_file:
            try:
                os.unlink(accounts_file)
            except OSError:
                pass


def _launch(worker, ctx, argv, cwd, token_env, name, project_id, status_path, qr, key_map, synthetic):
    cfg = ctx.config
    prefixer = CardPrefixer(_card_keys_from_queue(qr.get("queueJson")))
    reporter = _Reporter(ctx, name, project_id, status_path, synthetic, key_map, prefixer)
    interval = max(0.05, min(float(worker.heartbeat_seconds), MAX_REPORT_SECONDS))
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                reporter.cycle()
            except Exception:
                log.exception("trabajo %s: error en el reporte de estado", ctx.id)
            stop.wait(interval)

    thread = threading.Thread(target=loop, name=f"job-{ctx.id}-queue-status", daemon=True)

    def on_line(text):
        ctx.log(prefixer.apply(ctx.redactor.clean(text)))

    def on_start(pgid):
        reporter.pid = pgid
        procs.register(cfg.state_dir, ctx.id, pgid)
        thread.start()

    result = None
    try:
        result = worker.runner.run(argv, cwd, token_env, cfg.limits, on_line, ctx.cancel_event,
                                   on_start=on_start, limit_mode=worker.limit_mode, kill_after=worker.kill_after)
    except SpawnError as exc:
        return Outcome.fail(f"no se pudo lanzar el ejecutor de colas: {exc}")
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(timeout=30)
        if result is not None and reporter.pid is not None:
            if result.get("cancelled"):
                final = "cancelled"
            else:
                final = "done" if result.get("exit_code") == 0 else "failed"
            try:
                reporter.cycle(final_state=final)
            except Exception:
                log.exception("trabajo %s: error en el reporte final", ctx.id)
        try:
            procs.unregister(cfg.state_dir, ctx.id)
        except OSError:
            log.exception("trabajo %s: no se pudo borrar el registro del proceso", ctx.id)

    if result.get("cancelled"):
        return Outcome.cancel()
    state = (reporter.last_status or {}).get("state")
    if result.get("exit_code") == 0:
        return Outcome.ok({"exitCode": 0, "state": state})
    return Outcome.fail(f"el ejecutor de colas terminó con código {result.get('exit_code')}"
                        + (f" (estado: {state})" if state else ""))


# -- control_queue ------------------------------------------------------------------
def handle_control_queue(worker, ctx):
    payload = ctx.payload
    command = payload.get("command")
    if command not in CONTROL_COMMANDS:
        return Outcome.fail(f"orden de cola inválida (se admite: {', '.join(CONTROL_COMMANDS)})")
    queue_id = payload.get("queueId")
    known = recall_queue(ctx.config.state_dir, queue_id) if queue_id is not None else None
    name = payload.get("name") if NAME_RE.match(str(payload.get("name") or "")) else (known or {}).get("name")
    if not name:
        return Outcome.fail(f"cola desconocida para este agente (queueId {queue_id}): no se lanzó desde aquí")
    project_id = ctx.project_id or (known or {}).get("projectId")
    workspace = ctx.config.workspaces.get(project_id)
    if workspace is None:
        return Outcome.fail("workspace no configurado")
    try:
        qdir = queues_dir(workspace.path)
    except (CwdError, OSError) as exc:
        return Outcome.fail(f"carpeta de colas inválida: {exc}")
    control_path = os.path.join(qdir, f"{name}.control.json")
    with _CONTROL_LOCK:
        current = _read_json(control_path)
        last = current.get("seq") if isinstance(current, dict) else None
        seq = last + 1 if isinstance(last, int) and not isinstance(last, bool) and last >= 0 else 1
        _write_json_atomic(control_path, {"seq": seq, "command": command}, mode=0o644)
    ctx.log(f"orden '{command}' enviada a la cola {name} (seq {seq})")
    return Outcome.ok({"seq": seq, "command": command})


def register(handlers=HANDLERS):
    """Registra los dos manejadores en `handlers` (por omisión el `HANDLERS` global de `agent.worker`)."""
    handlers["run_queue"] = handle_run_queue
    handlers["control_queue"] = handle_control_queue
    return handlers
