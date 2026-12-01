"""Cliente HTTP de la API del agente de Factory (`/agent/*`). Solo `urllib`; sin secretos en errores."""
import http.client
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from .logsafe import Redactor

DEFAULT_TIMEOUT = 20
DEFAULT_RETRIES = 3  # reintentos tras el primer intento (4 intentos en total)
DEFAULT_BACKOFF = 1.0  # espera creciente: 1, 2, 4 s


MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")  # igual que conversation.MODEL_PATTERN

class ApiError(Exception):
    """Respuesta de error de la API: `status` HTTP, `code` estable del cuerpo `{ code, message }` y `message`."""

    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(f"{status} {code}: {message}")


MAX_LIVE_WAIT_MS = 25000


class ApiNetworkError(ApiError):
    """Error de red o tiempo agotado tras agotar los reintentos (`status` 0, `code` NETWORK_ERROR)."""

    def __init__(self, message):
        super().__init__(0, "NETWORK_ERROR", message)


_NETWORK_ERRORS = (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, http.client.HTTPException, OSError)


class ApiClient:
    def __init__(self, base_url, token, redactor=None, timeout=DEFAULT_TIMEOUT, retries=DEFAULT_RETRIES,
                 backoff=DEFAULT_BACKOFF, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.redactor = redactor if redactor is not None else Redactor()
        self.redactor.add(token)
        self._token = token
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._sleep = sleep

    def __repr__(self):
        return f"ApiClient({self.base_url!r})"

    # -- núcleo ---------------------------------------------------------
    def _request_once(self, method, path, body, raw_bytes=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self._token)
        req.add_header("Accept", "*/*" if raw_bytes else "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read()
        if raw_bytes:
            return raw
        return json.loads(raw) if raw else None

    def _error_from_http(self, exc):
        try:
            payload = json.loads(exc.read() or b"{}")
        except (ValueError, OSError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        code = payload.get("code") if isinstance(payload.get("code"), str) else "HTTP_ERROR"
        message = payload.get("message") if isinstance(payload.get("message"), str) else (exc.reason or "")
        clean = self.redactor.clean
        return ApiError(exc.code, clean(code), clean(message))

    def request(self, method, path, body=None, raw_bytes=False):
        """Petición con reintentos; devuelve el JSON decodificado, o los bytes tal cual con `raw_bytes=True`."""
        attempt = 0
        while True:
            try:
                return self._request_once(method, path, body, raw_bytes)
            except urllib.error.HTTPError as exc:
                err = self._error_from_http(exc)
                if exc.code < 500 or attempt >= self.retries:
                    raise err from None
            except _NETWORK_ERRORS as exc:
                if attempt >= self.retries:
                    raise ApiNetworkError(self.redactor.clean(f"{type(exc).__name__}: {exc}")) from None
            self._sleep(self.backoff * (2 ** attempt))
            attempt += 1

    # -- trabajos -------------------------------------------------------
    def list_jobs(self, limit=None):
        """GET /agent/jobs?limit -> `{ jobs: [...] }` (solo mira, no reclama)."""
        query = "?" + urllib.parse.urlencode({"limit": limit}) if limit is not None else ""
        return self.request("GET", "/agent/jobs" + query)

    def claim(self, kinds=None):
        """POST /agent/jobs/claim `{ kinds? }` -> `{ job: null | {...} }` (cuerpo completo, tal cual lo manda el back)."""
        return self.request("POST", "/agent/jobs/claim", {"kinds": list(kinds)} if kinds else {})

    def report_status(self, job_id, status, result=None, error_message=None):
        """POST /agent/jobs/:id/status `{ status, result?, errorMessage? }` -> `{ status, cancelRequested, leaseExpiresAt }`."""
        body = {"status": status}
        if result is not None:
            body["result"] = result
        if error_message is not None:
            body["errorMessage"] = self.redactor.clean(error_message)
        return self.request("POST", f"/agent/jobs/{job_id}/status", body)

    def send_logs(self, job_id, lines):
        """POST /agent/jobs/:id/logs `{ lines: [{ level, message, at? }] }` -> `{ lastSeq, cancelRequested }`.
        Limpia el `message` de cada línea con el redactor antes de enviarla."""
        clean = [dict(line, message=self.redactor.clean(line.get("message", ""))) for line in lines]
        return self.request("POST", f"/agent/jobs/{job_id}/logs", {"lines": clean})

    def get_process(self, job_id):
        """GET /agent/jobs/:id/process -> `{ code, kind, argv, workdir }`."""
        return self.request("GET", f"/agent/jobs/{job_id}/process")

    # -- conversación con la IA -----------------------------------------
    def get_conversation(self, job_id):
        """GET /agent/jobs/:jobId/conversation -> contexto del análisis más `conversationId`, `repos`, `messages`, `kanban`."""
        return self.request("GET", f"/agent/jobs/{job_id}/conversation")

    def get_requirement(self, job_id):
        """GET /agent/jobs/:jobId/requirement -> contexto del análisis de una pasada (sin `messages` ni `kanban`)."""
        return self.request("GET", f"/agent/jobs/{job_id}/requirement")

    def get_attachment_content(self, job_id, attachment_id):
        """GET /agent/jobs/:jobId/requirement/attachments/:attachmentId/content -> bytes del adjunto."""
        quoted = urllib.parse.quote(str(attachment_id), safe="")
        return self.request("GET", f"/agent/jobs/{job_id}/requirement/attachments/{quoted}/content", raw_bytes=True)

    def get_queue_split(self, job_id):
        """GET /agent/jobs/:jobId/queue-split -> `{ splitId, project, repos, card, sizeGate, limits }`."""
        return self.request("GET", f"/agent/jobs/{job_id}/queue-split")

    # -- sesión viva de la conversación ---------------------------------
    def live_session(self, job_id):
        """POST /agent/jobs/:jobId/conversation/session -> `{ conversationId }` (409 CONVERSATION_NO_LIVE_SESSION si no aplica)."""
        return self.request("POST", f"/agent/jobs/{job_id}/conversation/session", {})

    def live_next(self, job_id, wait_ms=0):
        """GET /agent/jobs/:jobId/conversation/next?waitMs -> `{ message: {seq, content, attachmentIds, audioIds,
        wantsResult, allowInternet} | null }`. `waitMs` se limita a 0..25000."""
        wait = max(0, min(int(wait_ms), MAX_LIVE_WAIT_MS))
        return self.request("GET", f"/agent/jobs/{job_id}/conversation/next?waitMs={wait}")

    def live_chunk(self, job_id, text):
        """POST /agent/jobs/:jobId/conversation/chunks `{ text }` -> `{ seq }`."""
        return self.request("POST", f"/agent/jobs/{job_id}/conversation/chunks", {"text": self.redactor.clean(text)})

    def live_reply(self, job_id, text, result=None, sources=None):
        """POST /agent/jobs/:jobId/conversation/reply `{ text, result?, sources? }` -> 204."""
        body = {"text": self.redactor.clean(text)}
        if result is not None:
            body["result"] = result
        if sources is not None:
            body["sources"] = sources
        return self.request("POST", f"/agent/jobs/{job_id}/conversation/reply", body)

    def live_close(self, job_id):
        """POST /agent/jobs/:jobId/conversation/close -> 204 (409 CONVERSATION_PENDING_MESSAGE si queda mensaje sin responder)."""
        return self.request("POST", f"/agent/jobs/{job_id}/conversation/close", {})

    def research_event(self, job_id, kind, text, sources=None):
        """POST /agent/jobs/:jobId/conversation/research/events `{ kind, text, sources? }` ->
        `{ seq, searchesUsed, fetchesUsed }`. `kind` ∈ web_search|web_fetch|kanban."""
        body = {"kind": kind, "text": self.redactor.clean(text)}
        if sources is not None:
            body["sources"] = sources
        return self.request("POST", f"/agent/jobs/{job_id}/conversation/research/events", body)

    # -- colas ----------------------------------------------------------
    def get_queue_run(self, job_id):
        """GET /agent/jobs/:jobId/queue-run -> `{ queueId, name, projectId, parallel, attempt, queueJson, command }`."""
        return self.request("GET", f"/agent/jobs/{job_id}/queue-run")

    def queue_status(self, job_id, body):
        """POST /agent/jobs/:jobId/queue-status `{ pid?, pidAlive, status }` -> `{ state, pendingCommand }`."""
        return self.request("POST", f"/agent/jobs/{job_id}/queue-status", body)

    # -- cuentas de Claude ----------------------------------------------
    def pick_account(self, exclude_ids=None, purpose=None, model=None):
        """POST /agent/claude-accounts/pick `{ purpose?, excludeIds?, model? }` -> `{ account: {..., token} }` o `{ account: null, reason, resetsAt }`.
        El token de la cuenta elegida se registra en el redactor."""
        body = {}
        if purpose is not None:
            body["purpose"] = purpose
        if exclude_ids:
            body["excludeIds"] = list(exclude_ids)
        if isinstance(model, str) and MODEL_PATTERN.match(model):
            body["model"] = model
        result = self.request("POST", "/agent/claude-accounts/pick", body)
        account = result.get("account") if isinstance(result, dict) else None
        if isinstance(account, dict):
            self.redactor.add(account.get("token"))
        return result

    def report_usage(self, account_id, five_hour, seven_day=None, resets_at=None):
        """POST /agent/claude-accounts/:id/usage `{ fiveHour, sevenDay?, resetsAt? }` -> `{ ok: true }`."""
        body = {"fiveHour": five_hour}
        if seven_day is not None:
            body["sevenDay"] = seven_day
        if resets_at is not None:
            body["resetsAt"] = resets_at
        return self.request("POST", f"/agent/claude-accounts/{account_id}/usage", body)

    def limit_hit(self, account_id, resets_at=None):
        """POST /agent/claude-accounts/:id/limit-hit `{ resetsAt? }` -> `{ limitedUntil }`."""
        return self.request("POST", f"/agent/claude-accounts/{account_id}/limit-hit",
                            {"resetsAt": resets_at} if resets_at is not None else {})
