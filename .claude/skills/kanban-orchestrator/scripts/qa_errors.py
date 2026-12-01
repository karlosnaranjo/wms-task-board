"""Errores de QA en archivo: lee y escribe `qa/<carpeta>/errores.md` (solo stdlib, sin red)."""
import os
import re
import tempfile

STATUSES = ("abierto", "corregido", "verificado")
FILE_NAME = "errores.md"
_HEADER = re.compile(r"^### ERROR-QA #(\d+)\s*$")
_KEYS = (("Estado", "status"), ("Fuente", "source"),
         ("Descripción", "description"), ("Evidencia", "evidence"))
_KEY_RE = re.compile(r"^(Estado|Fuente|Descripción|Evidencia):[ \t]?(.*)$")
_FIELD = dict(_KEYS)


class QAErrorsError(Exception):
    pass


def _check_folder(folder):
    if (not isinstance(folder, str) or not folder.strip() or "/" in folder
            or "\\" in folder or ".." in folder or "\0" in folder):
        raise QAErrorsError("carpeta inválida: %r" % (folder,))


def errors_path(root, folder):
    _check_folder(folder)
    return os.path.join(root, "qa", folder, FILE_NAME)


def parse_errors(text):
    errors = []
    cur = None
    key = None
    for line in text.splitlines():
        m = _HEADER.match(line)
        if m:
            cur = {"number": int(m.group(1)), "status": "", "source": "",
                   "description": "", "evidence": ""}
            errors.append(cur)
            key = None
            continue
        if cur is None:
            continue
        k = _KEY_RE.match(line)
        if k:
            key = _FIELD[k.group(1)]
            cur[key] = k.group(2)
        elif key is not None:
            cur[key] += "\n" + line
    for e in errors:
        for f in ("status", "source", "description", "evidence"):
            e[f] = e[f].strip("\n").rstrip()
    return errors


def render_errors(errors):
    blocks = []
    for e in errors:
        blocks.append("\n".join([
            "### ERROR-QA #%d" % e["number"],
            "Estado: %s" % e["status"],
            "Fuente: %s" % e["source"],
            "Descripción: %s" % e["description"],
            "Evidencia: %s" % e["evidence"]]))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def read_errors(root, folder):
    path = errors_path(root, folder)
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return parse_errors(fh.read())


def _write(root, folder, errors):
    path = errors_path(root, folder)
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".errores-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(render_errors(errors))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def add_error(root, folder, description, evidence="—", source="manual"):
    description = (description or "").strip()
    if not description:
        raise QAErrorsError("la descripción es obligatoria")
    errors = read_errors(root, folder)
    error = {"number": max([e["number"] for e in errors], default=0) + 1,
             "status": "abierto", "source": (source or "manual").strip(),
             "description": description, "evidence": (evidence or "—").strip()}
    errors.append(error)
    _write(root, folder, errors)
    return error


def set_status(root, folder, number, status):
    if status not in STATUSES:
        raise QAErrorsError("estado inválido: %r (válidos: %s)" % (status, ", ".join(STATUSES)))
    errors = read_errors(root, folder)
    for e in errors:
        if e["number"] == number:
            e["status"] = status
            _write(root, folder, errors)
            return e
    raise QAErrorsError("no existe el error #%s" % number)


_COMMENT_HEADER = re.compile(r"^\s*### ERROR-QA #(\d+)[ \t]*(?:\n|$)")
_SOURCE_LINE = re.compile(r"^Fuente:[ \t]?(.*)$")


def errors_from_comments(comments):
    """Reconstruye errores desde comentarios del conector (hilos raíz `### ERROR-QA #n`)."""
    comments = list(comments or [])
    errors = []
    for c in comments:
        message = c.get("message") or ""
        m = _COMMENT_HEADER.match(message)
        if not m or c.get("parent_comment_id"):
            continue
        lines = message[m.end():].splitlines()
        source = ""
        body = []
        for line in lines:
            s = _SOURCE_LINE.match(line)
            if s and not source:
                source = s.group(1).strip()
            else:
                body.append(line)
        replies = [r for r in comments
                   if r.get("parent_comment_id") is not None
                   and r.get("parent_comment_id") == c.get("id")]
        replies.sort(key=lambda r: str(r.get("created_at") or ""))
        fixed = bool(replies) and (replies[-1].get("message") or "").strip().lower() == "corregido"
        errors.append({"number": int(m.group(1)),
                       "status": "corregido" if fixed else "abierto",
                       "source": source, "description": "\n".join(body).strip(),
                       "evidence": "—"})
    return errors


def read_card_errors(root, folder, comments_loader=None):
    path = errors_path(root, folder)
    if os.path.isfile(path):
        return {"origin": "file", "errors": read_errors(root, folder)}
    if comments_loader is not None:
        return {"origin": "comments", "errors": errors_from_comments(comments_loader())}
    return {"origin": "none", "errors": []}
