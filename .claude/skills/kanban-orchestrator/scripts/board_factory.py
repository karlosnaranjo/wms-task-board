"""Cliente HTTP del tablero de Factory (back NestJS). Solo biblioteca estándar.

Config opcional `board_factory`: `base_url`, `project_id`, `email_env`, `password_env`. Los dos últimos son
NOMBRES de variables de entorno: el secreto nunca se guarda en archivos. Sin red ni lectura de entorno al importar.
"""
import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

from board_connector import ConnectorError

DEFAULT_TIMEOUT = 30


def _message(raw, status):
    """Mensaje del back (`{code, message}`) o texto genérico con el estado HTTP."""
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        data = {}
    msg = data.get("message") if isinstance(data, dict) else None
    if isinstance(msg, list):
        msg = "; ".join(str(m) for m in msg)
    return msg or "HTTP %s" % status


# ---- mapeo de ids al contrato entero ----

def column_id(column):
    """Columna del back → su `position` (1-based)."""
    return int(column["position"])


def columns_by_code(columns):
    """`{code: position}` para las columnas `backlog|sprint|dev|test|bad|ok|done` (claves de `config.columns`)."""
    return {c["code"]: column_id(c) for c in columns if c.get("code")}


def tag_ids(tags):
    """`{nombre: índice 1-based}` con las etiquetas ordenadas por nombre sin mayúsculas."""
    ordered = sorted(tags, key=lambda t: t["name"].lower())
    return {t["name"]: i for i, t in enumerate(ordered, 1)}


def card_id(card):
    """Tarjeta → su `number` (con respaldo al UUID)."""
    number = card.get("number")
    return int(number) if number is not None else card["id"]


class BoardFactoryClient:
    def __init__(self, base_url, project_id, email_env, password_env, timeout=DEFAULT_TIMEOUT, environ=None):
        if not base_url or not project_id or not email_env or not password_env:
            raise ConnectorError("board_factory requiere base_url, project_id, email_env y password_env")
        self.base_url = base_url.rstrip("/")
        self.project_id = project_id
        self.email_env = email_env
        self.password_env = password_env
        self.timeout = timeout
        self._environ = environ if environ is not None else os.environ
        self._token = None

    @classmethod
    def from_config(cls, cfg, **kw):
        bf = (cfg or {}).get("board_factory") or {}
        return cls(bf.get("base_url"), bf.get("project_id"), bf.get("email_env"), bf.get("password_env"), **kw)

    # ---- bajo nivel ----

    def _send(self, method, url, data=None, headers=None, auth=True):
        h = dict(headers or {})
        if auth and self._token:
            h["Authorization"] = "Bearer " + self._token
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise ConnectorError("No se pudo conectar con el tablero de Factory: %s" % e)

    def _url(self, path, query=None):
        url = "%s/projects/%s/board/%s" % (self.base_url, urllib.parse.quote(str(self.project_id), safe=""),
                                           path.lstrip("/"))
        if query:
            q = {k: v for k, v in query.items() if v is not None}
            if q:
                url += "?" + urllib.parse.urlencode(q, doseq=True)
        return url

    def _with_auth(self, method, url, data=None, headers=None):
        """Envía con token; ante 401 un solo reintento tras un nuevo login."""
        if not self._token:
            self.login()
        status, raw = self._send(method, url, data, headers)
        if status == 401:
            self.login()
            status, raw = self._send(method, url, data, headers)
        if status >= 400:
            raise ConnectorError(_message(raw, status))
        return raw

    # ---- API ----

    def login(self):
        email = self._environ.get(self.email_env)
        password = self._environ.get(self.password_env)
        if not email or not password:
            raise ConnectorError("Faltan las variables de entorno %s y/o %s con las credenciales del tablero"
                                 % (self.email_env, self.password_env))
        body = json.dumps({"email": email, "password": password}).encode("utf-8")
        status, raw = self._send("POST", self.base_url + "/auth/login", body,
                                 {"Content-Type": "application/json"}, auth=False)
        if status >= 400:
            raise ConnectorError(_message(raw, status))
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ConnectorError("Respuesta de login inválida")
        if data.get("twoFactorRequired") or data.get("twoFactorSetupRequired"):
            raise ConnectorError("El usuario del conector tiene 2FA: se exige un usuario de servicio sin 2FA")
        token = data.get("accessToken")
        if not token:
            raise ConnectorError("Respuesta de login sin accessToken")
        self._token = token
        return token

    def request(self, method, path, body=None, query=None):
        data, headers = None, {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        raw = self._with_auth(method.upper(), self._url(path, query), data, headers)
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ConnectorError("Respuesta no JSON del tablero")

    def upload(self, path, file_path, fields=None, field_name="file"):
        boundary = "----factory" + uuid.uuid4().hex
        parts = []
        for k, v in (fields or {}).items():
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                          % (boundary, k, v)).encode("utf-8"))
        name = os.path.basename(file_path)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(file_path, "rb") as f:
            content = f.read()
        quoted = name.replace('"', "%22").replace("\r", "").replace("\n", "")
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                      "Content-Type: %s\r\n\r\n" % (boundary, field_name, quoted, ctype)).encode("utf-8"))
        parts.append(content)
        parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
        headers = {"Content-Type": "multipart/form-data; boundary=" + boundary, "Accept": "application/json"}
        raw = self._with_auth("POST", self._url(path), b"".join(parts), headers)
        return json.loads(raw.decode("utf-8")) if raw else None

    def download(self, path, out_path):
        raw = self._with_auth("GET", self._url(path))
        with open(out_path, "wb") as f:
            f.write(raw)
        return out_path
