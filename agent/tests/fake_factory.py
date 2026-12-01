"""Factory falso reutilizable para las pruebas del agente (TASK-4, 5, 7 y 8). Solo stdlib.

Servidor `http.server` en un hilo (puerto 0) con estado en memoria que imita la API del agente del back
(`back/docs/modulos/jobs.md`, `queue-runs.md`, `claude-accounts.md`) y valida lo mismo que el back.

Uso:
    with FakeFactory(token="clave") as factory:        # factory.url -> http://127.0.0.1:<puerto>
        job_id = factory.add_job("run_process", {"processCode": "x"}, project_id="p1",
                                 process={"argv": ["echo", "hola"], "workdir": None})
        api = ApiClient(factory.url, "clave", retries=0)
        ...
        factory.wait_status(job_id, ("succeeded", "failed"), timeout=10)
        factory.request_cancel(job_id)      # pending -> cancelled; claimed/running -> cancelRequested=True
        factory.calls                       # lista de {method, path, body, status, response, at}
        factory.calls_to("/status")         # llamadas cuyo path termina así (o contiene el texto)
        factory.job(job_id)                 # copia del trabajo: status, result, errorMessage, cancelRequested, ...
        factory.logs(job_id)                # [{seq, level, message, at}]
        factory.status_calls(job_id)        # cuerpos enviados a /status de ese trabajo, en orden

Trabajos: `add_job(kind, payload=None, project_id="proj-1", priority=0, process=None, queue_run=None,
pending_command=None) -> id`. `process` sobreescribe la respuesta de `GET /process` de ese trabajo (por omisión
`factory.default_process`, `{code, kind, argv, workdir}`; `code` sale de `payload.processCode` si existe); `queue_run` la de `GET /queue-run`
(`factory.default_queue_run`). Reclamo por prioridad (mayor primero) y antigüedad, con filtro `kinds`.

Validaciones (mismas que el back): estados `running|succeeded|failed|cancelled` (400 si no); `failed` exige
`errorMessage` (<= 2000, si no 400 `JOB_STATUS_INVALID`); `result` <= 20 KB; `cancelled` solo si hubo solicitud (409);
estados finales no se reabren (409); `running` extiende el lease (`lease_seconds`, 120); lotes de logs de 1 a 200 líneas,
`level` info|warn|error, `message` 1 a 4000 (400 `JOB_LOGS_INVALID`); logs, `/process` y `/queue-run` solo sobre trabajos
vivos (409). Trabajo ajeno o inexistente: 404 `JOB_NOT_FOUND`. Token inválido: 401 `AGENT_TOKEN_INVALID`.
Al reclamar se barren los trabajos con lease vencido (`failed`, `lease_expired`). `factory.expire_lease(job_id)`
fuerza ese vencimiento.

Cuentas de Claude: `factory.accounts` (lista de dicts con `id, name, configDir, token, fiveHourUsed, sevenDayUsed,
usageResetsAt`; por omisión una cuenta `acc-1`). `pick` devuelve la primera no excluida o
`{account: None, reason: "none_active", resetsAt: None}`; `usage` valida 0..1; `limit-hit` -> `{limitedUntil}`.
Reportes recibidos en `factory.usage_reports` y `factory.limit_hits`.

Colas: `queue-status` valida `pidAlive` (bool) y `status.state`; guarda el último cuerpo en `factory.queue_reports[job_id]`
y responde `{state, pendingCommand}` (`factory.set_pending_command(job_id, "pause"|None)`; `queued` se guarda `launching`).

Espera de condiciones: `wait_for(predicado, timeout=10)`, `wait_status(job_id, estados, timeout=10)`.
"""
import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

JOB_KINDS = ("run_queue", "control_queue", "run_process")
LIVE = ("claimed", "running")
FINAL = ("succeeded", "failed", "cancelled")
LOG_LEVELS = ("info", "warn", "error")
RUN_STATES = ("queued", "running", "paused", "done", "failed", "cancelled")
MAX_RESULT_BYTES = 20 * 1024


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


_NO_CONTENT = object()  # respuesta 204 sin cuerpo


class _HttpError(Exception):
    def __init__(self, status, code, message="", **extra):
        self.status, self.code, self.message, self.extra = status, code, message or code, extra


class FakeFactory:
    def __init__(self, token="test-token", lease_seconds=120):
        self.token = token
        self.lease_seconds = lease_seconds
        self.calls = []
        self.jobs = {}
        self.job_logs = {}
        self.queue_reports = {}
        self.usage_reports = []
        self.limit_hits = []
        self.accounts = [{"id": "acc-1", "name": "Cuenta 1", "configDir": "/tmp/claude-acc-1", "token": "sk-fake-acc-1",
                          "fiveHourUsed": 0.1, "sevenDayUsed": 0.1, "usageResetsAt": None}]
        self.conversations = {}  # jobId -> contexto que devuelve GET /agent/jobs/:id/conversation
        self.live = {}  # jobId -> {"attached", "queue", "chunks", "replies", "closed", "events"}
        self.live_supported = True
        self.live_wait_cap = 0.3  # segundos máximos que `next` espera en el falso
        self.attachment_bytes = {}  # (jobId, attachmentId) -> bytes del adjunto
        self.default_process = {"code": "echo", "kind": "script", "argv": ["echo", "hola"], "workdir": None}
        self.default_queue_run = {"queueId": "q-1", "name": "cola", "projectId": "proj-1", "parallel": 1, "attempt": 1,
                                  "queueJson": {"cards": []}, "command": None}
        self._lock = threading.RLock()
        self._seq = 0
        handler = self._make_handler()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._server.daemon_threads = True
        self._thread = None

    # -- ciclo de vida --------------------------------------------------
    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self):
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
        if self._thread:
            self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -- API de pruebas -------------------------------------------------
    def add_job(self, kind, payload=None, project_id="proj-1", priority=0, process=None, queue_run=None,
                pending_command=None):
        with self._lock:
            self._seq += 1
            job_id = f"job-{self._seq}-{uuid.uuid4().hex[:6]}"
            self.jobs[job_id] = {
                "id": job_id, "projectId": project_id, "kind": kind, "payload": payload if payload is not None else {},
                "priority": priority, "status": "pending", "cancelRequested": False, "result": None,
                "errorMessage": None, "createdAt": _iso(datetime.now(timezone.utc)), "_order": self._seq,
                "_lease": None, "_process": process, "_queue_run": queue_run, "_pending_command": pending_command,
            }
            self.job_logs[job_id] = []
            return job_id

    def add_live_message(self, job_id, content, allow_internet=False, wants_result=False,
                         attachment_ids=None, audio_ids=None):
        """Encola un mensaje del usuario para la sesión viva del trabajo; devuelve su `seq`."""
        with self._lock:
            live = self._live_state(job_id)
            seq = live["_seq"] = live.get("_seq", 0) + 1
            live["queue"].append({"seq": seq, "content": content, "attachmentIds": list(attachment_ids or []),
                                  "audioIds": list(audio_ids or []), "wantsResult": wants_result,
                                  "allowInternet": allow_internet})
            return seq

    def _live_state(self, job_id):
        return self.live.setdefault(job_id, {"attached": False, "queue": [], "chunks": [], "replies": [],
                                             "closed": False, "events": []})

    def request_cancel(self, job_id):
        with self._lock:
            job = self.jobs[job_id]
            if job["status"] == "pending":
                job["status"] = "cancelled"
            elif job["status"] in LIVE:
                job["cancelRequested"] = True
            return job["status"]

    def expire_lease(self, job_id):
        with self._lock:
            self.jobs[job_id]["_lease"] = time.time() - 1

    def set_pending_command(self, job_id, command):
        with self._lock:
            self.jobs[job_id]["_pending_command"] = command

    def job(self, job_id):
        with self._lock:
            return {k: v for k, v in self.jobs[job_id].items() if not k.startswith("_")}

    def logs(self, job_id):
        with self._lock:
            return [dict(x) for x in self.job_logs[job_id]]

    def calls_to(self, fragment, method=None):
        with self._lock:
            return [c for c in self.calls if fragment in c["path"] and (method is None or c["method"] == method)]

    def status_calls(self, job_id):
        with self._lock:
            return [c["body"] for c in self.calls if c["method"] == "POST" and c["path"] == f"/agent/jobs/{job_id}/status"]

    def wait_for(self, predicate, timeout=10.0, interval=0.02):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate():
                return True
            time.sleep(interval)
        return bool(predicate())

    def wait_status(self, job_id, statuses, timeout=10.0):
        statuses = (statuses,) if isinstance(statuses, str) else tuple(statuses)
        return self.wait_for(lambda: self.job(job_id)["status"] in statuses, timeout)

    # -- lógica de endpoints (bajo candado) -----------------------------
    def _own(self, job_id, kind=None):
        job = self.jobs.get(job_id)
        if job is None or job["status"] == "pending" or (kind and job["kind"] != kind):
            raise _HttpError(404, "JOB_NOT_FOUND", "trabajo no encontrado", jobId=job_id)
        return job

    def _extend(self, job):
        job["_lease"] = time.time() + self.lease_seconds

    def _sweep(self):
        now = time.time()
        for job in self.jobs.values():
            if job["status"] in LIVE and job["_lease"] is not None and job["_lease"] < now:
                job["status"], job["errorMessage"] = "failed", "lease_expired"

    def _view(self, job):
        view = {k: v for k, v in job.items() if not k.startswith("_")}
        view["leaseExpiresAt"] = _iso(datetime.fromtimestamp(job["_lease"], timezone.utc)) if job["_lease"] else None
        return view

    def _list(self, query):
        limit = 20
        for part in query.split("&"):
            if part.startswith("limit="):
                limit = int(part[6:])
        if not 1 <= limit <= 50:
            raise _HttpError(400, "VALIDATION_ERROR", "limit")
        pending = sorted((j for j in self.jobs.values() if j["status"] == "pending"),
                         key=lambda j: (-j["priority"], j["_order"]))[:limit]
        return {"jobs": [{k: j[k] for k in ("id", "projectId", "kind", "payload", "priority", "createdAt")}
                         for j in pending]}

    def _claim(self, body):
        kinds = body.get("kinds") or list(JOB_KINDS)
        if not isinstance(kinds, list) or any(k not in JOB_KINDS for k in kinds):
            raise _HttpError(400, "VALIDATION_ERROR", "kinds")
        self._sweep()
        candidates = sorted((j for j in self.jobs.values() if j["status"] == "pending" and j["kind"] in kinds),
                            key=lambda j: (-j["priority"], j["_order"]))
        if not candidates:
            return {"job": None}
        job = candidates[0]
        job["status"] = "claimed"
        self._extend(job)
        return {"job": self._view(job)}

    def _status(self, job_id, body):
        job = self._own(job_id)
        status = body.get("status")
        if status not in ("running",) + FINAL:
            raise _HttpError(400, "VALIDATION_ERROR", "status inválido")
        if job["status"] not in LIVE:
            raise _HttpError(409, "JOB_STATUS_INVALID", "el trabajo ya no está vivo", jobId=job_id)
        if status == "failed":
            msg = body.get("errorMessage")
            if not isinstance(msg, str) or not msg.strip():
                raise _HttpError(409, "JOB_STATUS_INVALID", "failed exige errorMessage")
            if len(msg) > 2000:
                raise _HttpError(400, "JOB_STATUS_INVALID", "errorMessage demasiado largo", field="errorMessage")
        if status == "cancelled" and not job["cancelRequested"]:
            raise _HttpError(409, "JOB_STATUS_INVALID", "cancelled exige solicitud de cancelación")
        result = body.get("result")
        if result is not None and len(json.dumps(result).encode("utf-8")) > MAX_RESULT_BYTES:
            raise _HttpError(400, "JOB_STATUS_INVALID", "result demasiado grande", field="result")
        if status == "running":
            self._extend(job)
            job["status"] = "running"
        else:
            job["status"] = status
            job["result"] = result
            job["errorMessage"] = body.get("errorMessage") if status == "failed" else None
        return {"status": job["status"], "cancelRequested": job["cancelRequested"],
                "leaseExpiresAt": self._view(job)["leaseExpiresAt"]}

    def _logs(self, job_id, body):
        job = self._own(job_id)
        if job["status"] not in LIVE:
            raise _HttpError(409, "JOB_STATUS_INVALID", "el trabajo ya no está vivo", jobId=job_id)
        lines = body.get("lines")
        if not isinstance(lines, list) or not 1 <= len(lines) <= 200:
            raise _HttpError(400, "JOB_LOGS_INVALID", "lines", reason="lines")
        for line in lines:
            if not isinstance(line, dict) or line.get("level") not in LOG_LEVELS:
                raise _HttpError(400, "JOB_LOGS_INVALID", "level", reason="level")
            msg = line.get("message")
            if not isinstance(msg, str) or not 1 <= len(msg) <= 4000:
                raise _HttpError(400, "JOB_LOGS_INVALID", "message", reason="message")
        store = self.job_logs[job_id]
        for line in lines:
            store.append({"seq": len(store) + 1, "level": line["level"], "message": line["message"], "at": line.get("at")})
        self._extend(job)
        return {"lastSeq": len(store), "cancelRequested": job["cancelRequested"]}

    def _process(self, job_id):
        job = self._own(job_id, "run_process")
        if job["status"] not in LIVE:
            raise _HttpError(409, "JOB_STATUS_INVALID", "el trabajo no está vivo", jobId=job_id)
        base = dict(self.default_process)
        if isinstance(job["payload"], dict) and job["payload"].get("processCode"):
            base["code"] = job["payload"]["processCode"]
        base.update(job["_process"] or {})
        return base

    def _conversation(self, job_id):
        job = self._own(job_id, "run_process")
        if job["status"] not in LIVE or job_id not in self.conversations:
            raise _HttpError(404, "JOB_NOT_FOUND", "trabajo no encontrado", jobId=job_id)
        return self.conversations[job_id]

    def _live_open(self, job_id):
        self._conversation(job_id)
        return self._live_state(job_id)

    def _live_session(self, job_id):
        self._conversation(job_id)
        if not self.live_supported:
            raise _HttpError(409, "CONVERSATION_NO_LIVE_SESSION", "sin sesión viva", jobId=job_id)
        live = self._live_state(job_id)
        live["attached"], live["closed"] = True, False
        return {"conversationId": self.conversations[job_id].get("conversationId", "conv-1")}

    def _live_next(self, job_id, query):
        live = self._live_open(job_id)
        wait = 0.0
        for pair in query.split("&"):
            key, _, value = pair.partition("=")
            if key == "waitMs" and value.isdigit():
                wait = min(int(value), 25000) / 1000.0
        wait = min(wait, self.live_wait_cap)
        deadline = time.time() + wait
        while not live["queue"] and time.time() < deadline:
            self._lock.release()  # el RLock lo toma el handler una vez: dejar pasar a quien encola
            try:
                time.sleep(0.02)
            finally:
                self._lock.acquire()
        return {"message": live["queue"][0] if live["queue"] else None}

    def _live_chunk(self, job_id, body):
        live = self._live_open(job_id)
        if not isinstance(body.get("text"), str):
            raise _HttpError(400, "VALIDATION_ERROR", "text")
        live["chunks"].append(body["text"])
        return {"seq": len(live["chunks"])}

    def _live_reply(self, job_id, body):
        live = self._live_open(job_id)
        if not isinstance(body.get("text"), str):
            raise _HttpError(400, "VALIDATION_ERROR", "text")
        live["replies"].append(body)
        if live["queue"]:
            live["queue"].pop(0)
        return _NO_CONTENT

    def _live_close(self, job_id):
        live = self._live_open(job_id)
        if live["queue"]:
            raise _HttpError(409, "CONVERSATION_PENDING_MESSAGE", "mensaje sin responder", jobId=job_id)
        live["closed"], live["attached"] = True, False
        return _NO_CONTENT

    def _research_event(self, job_id, body):
        live = self._live_open(job_id)
        if body.get("kind") not in ("web_search", "web_fetch", "kanban") or not isinstance(body.get("text"), str):
            raise _HttpError(400, "VALIDATION_ERROR", "kind")
        live["events"].append(body)
        events = live["events"]
        return {"seq": len(events), "searchesUsed": sum(e["kind"] == "web_search" for e in events),
                "fetchesUsed": sum(e["kind"] == "web_fetch" for e in events)}

    def _attachment(self, job_id, attachment_id):
        self._conversation(job_id)
        data = self.attachment_bytes.get((job_id, attachment_id))
        if data is None:
            raise _HttpError(404, "ATTACHMENT_NOT_FOUND", "adjunto no encontrado")
        return data

    def _queue_run(self, job_id):
        job = self._own(job_id, "run_queue")
        if job["status"] not in LIVE:
            raise _HttpError(409, "QUEUE_RUN_NOT_OPEN", "ejecución no abierta", jobId=job_id)
        base = dict(self.default_queue_run, projectId=job["projectId"])
        base.update(job["_queue_run"] or {})
        return base

    def _queue_status(self, job_id, body):
        job = self._own(job_id, "run_queue")
        if job["status"] not in LIVE:
            raise _HttpError(409, "QUEUE_RUN_NOT_OPEN", "ejecución no abierta", jobId=job_id)
        status = body.get("status")
        if not isinstance(body.get("pidAlive"), bool):
            raise _HttpError(400, "QUEUE_RUN_REPORT_INVALID", "pidAlive", field="pidAlive")
        if not isinstance(status, dict) or status.get("state") not in RUN_STATES:
            raise _HttpError(400, "QUEUE_RUN_REPORT_INVALID", "status.state", field="status.state")
        self.queue_reports[job_id] = body
        state = "launching" if status["state"] == "queued" else status["state"]
        return {"state": state, "pendingCommand": job["_pending_command"]}

    def _pick(self, body):
        excluded = body.get("excludeIds") or []
        for acc in self.accounts:
            if acc["id"] not in excluded:
                return {"account": dict(acc)}
        return {"account": None, "reason": "none_active", "resetsAt": None}

    def _account(self, acc_id):
        if not any(a["id"] == acc_id for a in self.accounts):
            raise _HttpError(404, "CLAUDE_ACCOUNT_NOT_FOUND", "cuenta no encontrada")

    def _usage(self, acc_id, body):
        self._account(acc_id)
        for key in ("fiveHour", "sevenDay"):
            if key in body and (not isinstance(body[key], (int, float)) or isinstance(body[key], bool)
                                or not 0 <= body[key] <= 1):
                raise _HttpError(400, "CLAUDE_ACCOUNT_USAGE_INVALID", key, field=key)
        if not isinstance(body.get("fiveHour"), (int, float)):
            raise _HttpError(400, "CLAUDE_ACCOUNT_USAGE_INVALID", "fiveHour", field="fiveHour")
        self.usage_reports.append(dict(body, accountId=acc_id))
        return {"ok": True}

    def _limit_hit(self, acc_id, body):
        self._account(acc_id)
        self.limit_hits.append(dict(body, accountId=acc_id))
        until = body.get("resetsAt") or _iso(datetime.now(timezone.utc) + timedelta(hours=1))
        return {"limitedUntil": until}

    def _route(self, method, path, query, body):
        parts = [p for p in path.split("/") if p]
        if parts[:1] != ["agent"]:
            raise _HttpError(404, "NOT_FOUND")
        rest = parts[1:]
        if method == "GET" and rest == ["jobs"]:
            return self._list(query)
        if method == "POST" and rest == ["jobs", "claim"]:
            return self._claim(body)
        if rest[:1] == ["jobs"] and len(rest) == 3:
            job_id, action = rest[1], rest[2]
            if method == "POST" and action == "status":
                return self._status(job_id, body)
            if method == "POST" and action == "logs":
                return self._logs(job_id, body)
            if method == "GET" and action == "process":
                return self._process(job_id)
            if method == "GET" and action == "queue-run":
                return self._queue_run(job_id)
            if method == "POST" and action == "queue-status":
                return self._queue_status(job_id, body)
            if method == "GET" and action in ("conversation", "requirement"):
                return self._conversation(job_id)
        if rest[:1] == ["jobs"] and len(rest) in (4, 5, 6) and rest[2] == "conversation":
            job_id, tail = rest[1], rest[3:]
            if method == "POST" and tail == ["session"]:
                return self._live_session(job_id)
            if method == "GET" and tail == ["next"]:
                return self._live_next(job_id, query)
            if method == "POST" and tail == ["chunks"]:
                return self._live_chunk(job_id, body)
            if method == "POST" and tail == ["reply"]:
                return self._live_reply(job_id, body)
            if method == "POST" and tail == ["close"]:
                return self._live_close(job_id)
            if method == "POST" and tail == ["research", "events"]:
                return self._research_event(job_id, body)
        if (method == "GET" and len(rest) == 6 and rest[0] == "jobs" and rest[2:4] == ["requirement", "attachments"]
                and rest[5] == "content"):
            return self._attachment(rest[1], rest[4])
        if method == "POST" and rest == ["claude-accounts", "pick"]:
            return self._pick(body)
        if method == "POST" and rest[:1] == ["claude-accounts"] and len(rest) == 3:
            if rest[2] == "usage":
                return self._usage(rest[1], body)
            if rest[2] == "limit-hit":
                return self._limit_hit(rest[1], body)
        raise _HttpError(404, "NOT_FOUND")

    def _make_handler(self):
        factory = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _handle(self, method):
                path, _, query = self.path.partition("?")
                raw = b""
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    raw = self.rfile.read(length)
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = None
                with factory._lock:
                    status, payload = 200, None
                    try:
                        if self.headers.get("Authorization") != "Bearer " + factory.token:
                            raise _HttpError(401, "AGENT_TOKEN_INVALID", "clave inválida")
                        if body is None or not isinstance(body, dict):
                            raise _HttpError(400, "VALIDATION_ERROR", "cuerpo inválido")
                        payload = factory._route(method, path, query, body)
                    except _HttpError as exc:
                        status = exc.status
                        payload = {"code": exc.code, "message": exc.message, **exc.extra}
                    factory.calls.append({"method": method, "path": path, "body": body, "status": status,
                                          "response": "<bytes>" if isinstance(payload, bytes) else (None if payload is _NO_CONTENT else payload),
                                          "at": time.time()})
                if payload is _NO_CONTENT:
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                is_bytes = isinstance(payload, bytes)
                data = payload if is_bytes else json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/octet-stream" if is_bytes else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        return Handler
