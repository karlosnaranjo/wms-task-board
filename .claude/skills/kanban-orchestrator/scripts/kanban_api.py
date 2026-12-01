#!/usr/bin/env python3
"""Helper CLI para la API del Kanban admin de este proyecto.

Lee config.local.json (en la raíz de este repo), autentica con el token del bot (esquema
Bearer) y expone los endpoints que el orquestador necesita. Solo stdlib (urllib).

NUNCA hardcodea IDs ni token: todo viene de config.local.json.
"""
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse

# Raíz del repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/kanban-orchestrator/scripts/kanban_api.py)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")


def load_config():
    path = os.environ.get("KANBAN_CONFIG") or CONFIG_PATH
    if not os.path.exists(path):
        die(f"No existe {path}. Copia config.example.json a config.local.json y pega el token.")
    with open(path) as f:
        cfg = json.load(f)
    if cfg.get("board_connector", "admin") == "admin":
        token = cfg.get("admin_api", {}).get("token", "")
        if not token or token.startswith("PEGAR"):
            die("config.local.json no tiene un token válido en admin_api.token.")
    return cfg


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def api(cfg, method, path, data=None, files=None, raw=False):
    base = cfg["admin_api"]["base_url"].rstrip("/")
    url = f"{base}/{path.lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {cfg['admin_api']['token']}",
        "Accept": "application/json",
    }
    body = None
    if files:
        # multipart/form-data simple (para adjuntos)
        boundary = "----kanbanorch"
        parts = []
        for k, v in (data or {}).items():
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n")
        for field, filepath in files.items():
            fname = os.path.basename(filepath)
            with open(filepath, "rb") as fh:
                content = fh.read()
            head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
                    f"filename=\"{fname}\"\r\nContent-Type: application/octet-stream\r\n\r\n")
            body = b"".join(p.encode() for p in parts) + head.encode() + content + f"\r\n--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            if raw:
                # Bytes crudos, sin json.loads — usado para descargar adjuntos binarios
                # (kanban/card-attachments/{id}/open puede devolver el archivo directo, o
                # un 302 a una URL firmada si el disco es S3/R2/GCS; urllib sigue redirects
                # por defecto, así que ambos casos funcionan igual).
                return resp.read()
            raw_text = resp.read().decode()
            return json.loads(raw_text) if raw_text else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        die(f"{method} {path} → HTTP {e.code}: {detail}", code=2)
    except urllib.error.URLError as e:
        die(f"{method} {path} → no se pudo conectar: {e.reason}", code=2)


def unwrap(resp):
    return resp.get("data", resp) if isinstance(resp, dict) else resp


def brief(resp):
    """Salida corta de los comandos que escriben (move, tag-*, assign, archive...): el API devuelve la
    tarjeta completa (~13 KB) y cada byte impreso se relee en todas las llamadas siguientes. Se imprime
    solo lo que hace falta para confirmar. KANBAN_VERBOSE=1 imprime la respuesta completa."""
    if os.environ.get("KANBAN_VERBOSE"):
        return json.dumps(resp, ensure_ascii=False)
    d = unwrap(resp)
    if not isinstance(d, dict):
        return json.dumps(resp, ensure_ascii=False)
    out = {"ok": True}
    for k in ("id", "number", "title", "column_id", "archived_at"):
        if k in d:
            out[k] = d[k]
    if isinstance(d.get("tags"), list):
        out["tags"] = [t.get("name") for t in d["tags"]]
    if isinstance(d.get("assignees"), list):
        out["assignees"] = [a.get("id") for a in d["assignees"]]
    return json.dumps(out, ensure_ascii=False)


# ---- subcomandos ----

def cmd_config(cfg, args):
    safe = json.loads(json.dumps(cfg))
    safe["admin_api"]["token"] = "***" + cfg["admin_api"]["token"][-4:]
    print(json.dumps(safe, indent=2, ensure_ascii=False))


def cmd_board(cfg, args):
    b = unwrap(api(cfg, "GET", f"kanban/boards/{cfg['board_id']}"))
    cols = {c["id"]: c["name"] for c in b.get("columns", [])}
    print(json.dumps({"id": b.get("id"), "name": b.get("name"), "columns": cols}, indent=2, ensure_ascii=False))


def cmd_tags(cfg, args):
    r = api(cfg, "GET", f"kanban/tags?board_id={cfg['board_id']}")
    tags = {t["id"]: t["name"] for t in r.get("data", [])}
    print(json.dumps(tags, indent=2, ensure_ascii=False))


def _all_cards(cfg):
    b = unwrap(api(cfg, "GET", f"kanban/boards/{cfg['board_id']}"))
    cards = b.get("cards")
    if not cards:
        cards = [k for c in b.get("columns", []) for k in c.get("cards", [])]
    return b, cards


def cmd_cards(cfg, args):
    b, cards = _all_cards(cfg)
    cols = {c["id"]: c["name"] for c in b.get("columns", [])}
    # mapa card_id -> requirement (para marcar origen A)
    reqs = unwrap(api(cfg, "GET", "requirements?per_page=500"))
    req_by_card = {}
    for r in (reqs if isinstance(reqs, list) else []):
        if r.get("kanban_card_id"):
            req_by_card[r["kanban_card_id"]] = r.get("requirement_number") or r.get("id")
    out = []
    ia_tag = cfg["tags"]["ia"]
    # Columnas fuera del flujo del orquestador: Liberado (fin de ciclo) y Archivado (ya
    # descartadas por un humano). Ninguna de las dos aporta nada al barrido — ver
    # "Columnas excluidas del barrido" en CLAUDE.md (raíz de este repo).
    excluded_columns = {c for c in (cfg["columns"].get("liberado"), cfg["columns"].get("archivado")) if c}
    for k in cards:
        if k.get("archived_at") or k.get("is_archived"):
            continue
        if k.get("column_id") in excluded_columns:
            continue
        tags = [(t.get("id"), t.get("name")) for t in (k.get("tags") or [])]
        has_ia = any(tid == ia_tag for tid, _ in tags)
        has_req = k.get("id") in req_by_card
        out.append({
            "id": k.get("id"),
            "number": k.get("number"),
            "title": k.get("title"),
            "column_id": k.get("column_id"),
            "column": cols.get(k.get("column_id")),
            "tags": [n for _, n in tags],
            "assignees": [a.get("id") for a in (k.get("assignees") or [])],
            "managed": bool(has_ia or has_req),
            "origin": "requerimiento" if has_req else ("tarjeta-IA" if has_ia else None),
            "requirement": req_by_card.get(k.get("id")),
        })
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_card(cfg, args):
    cid = args[0]
    b, cards = _all_cards(cfg)
    card = next((k for k in cards if str(k.get("id")) == str(cid)), None)
    print(json.dumps(card, indent=2, ensure_ascii=False))


def cmd_card_comments(cfg, args):
    cid = args[0]
    all_comments = []
    page = 1
    while True:
        resp = api(cfg, "GET", f"kanban/cards/{cid}/comments?page={page}")
        data = resp.get("data", resp) if isinstance(resp, dict) else resp
        all_comments.extend(data)
        meta = resp.get("meta") if isinstance(resp, dict) else None
        if not meta or page >= meta.get("last_page", 1):
            break
        page += 1
    print(json.dumps(all_comments, indent=2, ensure_ascii=False))


def _resolve_requirement_id(cfg, ref):
    """Acepta id numérico o requirement_number (ej. FIX-2026-001) y devuelve el id."""
    if str(ref).isdigit():
        return ref
    reqs = unwrap(api(cfg, "GET", "requirements?per_page=500"))
    for r in (reqs if isinstance(reqs, list) else []):
        if r.get("requirement_number") == ref:
            return r.get("id")
    die(f"no se encontró requerimiento con número '{ref}'.", code=2)


def cmd_requirement(cfg, args):
    rid = _resolve_requirement_id(cfg, args[0])
    print(json.dumps(unwrap(api(cfg, "GET", f"requirements/{rid}")), indent=2, ensure_ascii=False))


def cmd_comment_card(cfg, args):
    # comment-card <card_id> <message> [parent_comment_id]
    cid, msg = args[0], args[1]
    payload = {"message": msg}
    if len(args) > 2 and args[2]:
        payload["parent_comment_id"] = int(args[2])
    print(json.dumps(api(cfg, "POST", f"kanban/cards/{cid}/comments", payload), ensure_ascii=False))


def cmd_comment_req(cfg, args):
    rid, body = _resolve_requirement_id(cfg, args[0]), args[1]
    print(json.dumps(api(cfg, "POST", f"requirements/{rid}/comments", {"body": body}), ensure_ascii=False))


def cmd_move(cfg, args):
    cid, col = args[0], int(args[1])
    print(brief(api(cfg, "POST", f"kanban/cards/{cid}/move", {"to_column_id": col})))


def cmd_create_card(cfg, args):
    # create-card '<title>' '<description>' [number=F0-01] [priority_id=1] [tag_ids=7,8] [assignee_ids=2]
    # column siempre Backlog (config.columns.backlog) — creación manual de tarjetas gestionadas
    # (origen B, ver docs/flujo-entrada-y-tarjetas.md "Creación de tarjetas manuales desde sesiones de IA").
    if len(args) < 2:
        die("Uso: create-card '<title>' '<description>' [number=..] [priority_id=..] [tag_ids=1,2] [assignee_ids=1,2]")
    title, description = args[0], args[1]
    payload = {
        "board_id": cfg["board_id"],
        "column_id": cfg["columns"]["backlog"],
        "title": title,
        "description": description,
    }
    for kv in args[2:]:
        if "=" not in kv:
            die(f"argumento inválido (esperaba key=value): {kv}")
        k, v = kv.split("=", 1)
        if k == "number":
            payload["number"] = v
        elif k == "priority_id":
            payload["priority_id"] = int(v)
        elif k == "tag_ids":
            payload["tag_ids"] = [int(x) for x in v.split(",") if x]
        elif k == "assignee_ids":
            payload["assignee_ids"] = [int(x) for x in v.split(",") if x]
        else:
            die(f"campo desconocido: {k}")
    print(brief(api(cfg, "POST", "kanban/cards", payload)))


def cmd_archive(cfg, args):
    cid = args[0]
    print(brief(api(cfg, "POST", f"kanban/cards/{cid}/archive")))


def cmd_unarchive(cfg, args):
    cid = args[0]
    print(brief(api(cfg, "POST", f"kanban/cards/{cid}/unarchive")))


def _current_tag_ids(cfg, cid):
    b, cards = _all_cards(cfg)
    card = next((k for k in cards if str(k.get("id")) == str(cid)), {})
    return [t["id"] for t in (card.get("tags") or [])]


def _current_tag_ids_strict(cfg, cid):
    # Nunca operar tags sobre una tarjeta que no se encontró: con [] de fallback,
    # un PUT de tag_ids borraría los tags existentes de la tarjeta real.
    b, cards = _all_cards(cfg)
    card = next((k for k in cards if str(k.get("id")) == str(cid)), None)
    if card is None:
        die(f"tag-add/tag-remove: no se encontró la tarjeta {cid} en el board — no se tocan sus tags.", code=2)
    return [t["id"] for t in (card.get("tags") or [])]


def cmd_tag_add(cfg, args):
    cid, tag = args[0], int(args[1])
    ids = sorted(set(_current_tag_ids_strict(cfg, cid) + [tag]))
    resp = api(cfg, "PUT", f"kanban/cards/{cid}", {"tag_ids": ids})
    # Verificación post-escritura: el 200 del API no garantiza que el tag quedó
    # (campos ignorados, guardado concurrente desde el modal del admin, etc.).
    applied = {t["id"] for t in (unwrap(resp).get("tags") or [])}
    if tag not in applied:
        print(brief(resp))
        die(f"tag-add: el API respondió OK pero la tarjeta {cid} NO quedó con el tag {tag} (tags actuales: {sorted(applied)}).", code=3)
    print(brief(resp))


def cmd_tag_remove(cfg, args):
    cid, tag = args[0], int(args[1])
    ids = [t for t in _current_tag_ids_strict(cfg, cid) if t != tag]
    resp = api(cfg, "PUT", f"kanban/cards/{cid}", {"tag_ids": ids})
    applied = {t["id"] for t in (unwrap(resp).get("tags") or [])}
    if tag in applied:
        print(brief(resp))
        die(f"tag-remove: el API respondió OK pero la tarjeta {cid} SIGUE con el tag {tag}.", code=3)
    print(brief(resp))


def cmd_assign(cfg, args):
    cid = args[0]
    user_ids = [int(x) for x in args[1].split(",") if x.strip()]
    print(brief(api(cfg, "PUT", f"kanban/cards/{cid}", {"assignee_ids": user_ids})))


def cmd_checklist(cfg, args):
    cid, title = args[0], args[1]
    print(json.dumps(api(cfg, "POST", "kanban/checklists", {"card_id": int(cid), "title": title}), ensure_ascii=False))


def cmd_checklist_item(cfg, args):
    chid, title = args[0], args[1]
    print(json.dumps(api(cfg, "POST", "kanban/checklist-items", {"checklist_id": int(chid), "title": title}), ensure_ascii=False))


# Campos que acepta PUT kanban/checklist-items/{id}. Cualquier otra clave (o un
# argumento estilo flag como "--title") aborta: algunos admins ignoran en silencio los
# campos desconocidos y responden 200 "Tarea actualizada" sin cambiar nada.
_ITEM_UPDATE_FIELDS = {"title", "percent", "is_done", "start_date", "end_date",
                       "priority_id", "depends_on_item_id", "position", "assignee_ids"}


def cmd_item_update(cfg, args):
    # item-update <item_id> key=value ...   (ej. title="..." percent=100 is_done=true)
    item = args[0]
    payload = {}
    for kv in args[1:]:
        k, sep, v = kv.partition("=")
        if not sep or k.startswith("-"):
            die(f"item-update: argumento inválido {kv!r} — la sintaxis es key=value "
                f"(ej. percent=100 is_done=true), no flags. Campos: {sorted(_ITEM_UPDATE_FIELDS)}", code=2)
        if k not in _ITEM_UPDATE_FIELDS:
            die(f"item-update: campo desconocido {k!r} — el API lo ignoraría en silencio. "
                f"Campos válidos: {sorted(_ITEM_UPDATE_FIELDS)}", code=2)
        if v.isdigit():
            v = int(v)
        elif v.lower() in ("true", "false"):
            v = v.lower() == "true"
        payload[k] = v
    if not payload:
        die("item-update: no se pasó ningún campo a actualizar.", code=2)
    resp = api(cfg, "PUT", f"kanban/checklist-items/{item}", payload)
    # Verificación post-escritura: comparar lo pedido contra lo que devolvió el API.
    data = unwrap(resp)
    stale = {k: data.get(k) for k, v in payload.items() if k in data and data.get(k) != v}
    if stale:
        print(brief(resp))
        die(f"item-update: el API respondió OK pero el item {item} NO refleja los cambios: {stale}", code=3)
    print(brief(resp))


def cmd_attach(cfg, args):
    cid, filepath = args[0], args[1]
    title = args[2] if len(args) > 2 else os.path.basename(filepath)
    print(json.dumps(api(cfg, "POST", f"kanban/cards/{cid}/attachments",
                         data={"title": title}, files={"file": filepath}), ensure_ascii=False))


def cmd_attachments(cfg, args):
    # attachments <card_id> — lista los adjuntos de la tarjeta (vienen en el payload del board)
    cid = args[0]
    b, cards = _all_cards(cfg)
    card = next((k for k in cards if str(k.get("id")) == str(cid)), None)
    if card is None:
        die(f"no se encontró la tarjeta {cid} en el board.", code=2)
    out = [
        {k: a.get(k) for k in ("id", "title", "original_name", "file_name", "created_at")}
        for a in (card.get("attachments") or [])
    ]
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_attach_delete(cfg, args):
    # attach-delete <attachment_id>
    print(json.dumps(api(cfg, "DELETE", f"kanban/card-attachments/{args[0]}"), ensure_ascii=False))


def cmd_attach_download(cfg, args):
    # attach-download <attachment_id> <output_path> — descarga los bytes crudos del adjunto
    # (GET kanban/card-attachments/{id}/open), sin decodificar JSON. Usado para leer el Excel
    # de QA Consultor en "Pruebas Erróneas".
    attachment_id, out_path = args[0], args[1]
    content = api(cfg, "GET", f"kanban/card-attachments/{attachment_id}/open", raw=True)
    with open(out_path, "wb") as f:
        f.write(content)
    print(json.dumps({"attachment_id": attachment_id, "saved_to": out_path, "bytes": len(content)},
                     ensure_ascii=False))


def _board_processes_by_code(cfg):
    b = unwrap(api(cfg, "GET", f"kanban/boards/{cfg['board_id']}"))
    by_code = {}
    for bp in (b.get("board_processes") or []):
        code = ((bp.get("process") or {}).get("code") or "").upper()
        if code:
            by_code[code] = bp
    return by_code


def cmd_board_processes(cfg, args):
    # board-processes — procesos asociados al board, con el id de la relación (board_process_id)
    by_code = _board_processes_by_code(cfg)
    out = [
        {
            "board_process_id": bp.get("id"),
            "process_id": bp.get("process_id"),
            "code": code,
            "name": (bp.get("process") or {}).get("name"),
            "position": bp.get("position"),
        }
        for code, bp in sorted(by_code.items(), key=lambda item: item[1].get("position") or 0)
    ]
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_card_times(cfg, args):
    # card-times <card_id> <CODIGO=horas> [<CODIGO=horas> ...] [pct=<porcentaje>]
    # Resuelve cada código de proceso contra los procesos del board (board_process_id) y
    # hace upsert vía PUT kanban/cards/{id}/process-times. Los procesos del board que no
    # se pasan quedan intactos (el endpoint nunca borra). Los códigos que el board no
    # tiene asociados se reportan en missing_codes (no es error).
    cid = args[0]
    by_code = _board_processes_by_code(cfg)
    times, payload, missing = [], {}, []
    for kv in args[1:]:
        k, _, v = kv.partition("=")
        if not v:
            die(f"argumento inválido '{kv}': usa CODIGO=horas o pct=<porcentaje>.", code=2)
        if k.lower() == "pct":
            payload["additional_time_percent"] = float(v)
            continue
        code = k.upper()
        if code not in by_code:
            missing.append(code)
            continue
        times.append({"board_process_id": by_code[code]["id"], "hours": float(v)})
    if times:
        payload["times"] = times
    if not payload:
        die("nada que guardar: ningún código coincide con los procesos del board y no se pasó pct=.", code=2)
    card = unwrap(api(cfg, "PUT", f"kanban/cards/{cid}/process-times", payload))
    print(json.dumps({
        "saved_codes": [c for c in by_code if any(t["board_process_id"] == by_code[c]["id"] for t in times)],
        "missing_codes": missing,
        "additional_time_percent": card.get("additional_time_percent"),
        "total_process_hours": card.get("total_process_hours"),
        "total_time_hours": card.get("total_time_hours"),
        "total_time_days": card.get("total_time_days"),
    }, ensure_ascii=False))


COMMANDS = {
    "config": cmd_config, "board": cmd_board, "tags": cmd_tags, "cards": cmd_cards, "card": cmd_card,
    "card-comments": cmd_card_comments, "requirement": cmd_requirement,
    "comment-card": cmd_comment_card, "comment-req": cmd_comment_req, "move": cmd_move,
    "create-card": cmd_create_card,
    "archive": cmd_archive, "unarchive": cmd_unarchive,
    "tag-add": cmd_tag_add, "tag-remove": cmd_tag_remove, "assign": cmd_assign,
    "checklist": cmd_checklist, "checklist-item": cmd_checklist_item,
    "item-update": cmd_item_update, "attach": cmd_attach,
    "attachments": cmd_attachments, "attach-delete": cmd_attach_delete,
    "attach-download": cmd_attach_download,
    "board-processes": cmd_board_processes, "card-times": cmd_card_times,
}


def cmd_profile(args):
    """profile show|validate|stages|branches: lee el perfil del proyecto; sin token ni red."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import project_profile
    import project_stages
    action = args[0] if args else ""
    if action not in ("show", "validate", "stages", "branches"):
        die("uso: kanban_api.py profile show|validate|stages|branches")
    try:
        data = project_profile.load_profile()
    except project_profile.ProfileError as e:
        print(str(e))
        sys.exit(2)
    if action == "stages":
        for k in project_stages.used_stages(data):
            print(f"{k}\t{project_stages.stage_name(data, k)}")
        return
    if action == "branches":
        print(f"main={project_stages.main_branch(data)}")
        print(f"integration={project_stages.integration_branch(data)}")
        return
    if action == "show":
        print(json.dumps(data if data is not None else {}, ensure_ascii=False, indent=2))
        return
    if data is None:
        print("sin perfil: se usa el comportamiento actual")
        return
    errors = project_profile.validate_profile(data)
    if errors:
        print("\n".join(errors))
        sys.exit(2)
    print("OK")


def _qa_fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def _qa_opts(args, allowed):
    """Separa posicionales y opciones `--nombre valor`; error (exit 2) si algo no es válido."""
    pos, opts, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if a[2:] not in allowed or i + 1 >= len(args):
                _qa_fail(f"opción inválida o sin valor: {a}")
            opts[a[2:]] = args[i + 1]
            i += 2
        else:
            pos.append(a)
            i += 1
    return pos, opts


def _qa_run_connector(cfg, op, op_args):
    """Ejecuta una operación del conector capturando su stdout."""
    import contextlib
    import io
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from board_connector import get_connector
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        get_connector(cfg).run(op, op_args)
    return buf.getvalue()


def _read_xlsx_fallas(xlsx):
    import subprocess
    reader = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qa_xlsx_read_fallas.py")
    r = subprocess.run([sys.executable, reader, xlsx], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        _qa_fail(f"no se pudo leer el Excel: {(r.stderr or r.stdout).strip()}")
    try:
        return json.loads(r.stdout)
    except ValueError:
        _qa_fail("el lector de Excel no devolvió JSON válido.")


def cmd_qa_errors(args):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import qa_errors
    if not args or args[0] in ("-h", "--help"):
        print("uso: kanban_api.py qa-errors list|add|set-status|import-xlsx <carpeta> ...")
        sys.exit(0 if args else 2)
    sub, rest = args[0], args[1:]
    try:
        if sub == "list":
            pos, o = _qa_opts(rest, {"card"})
            if len(pos) != 1:
                _qa_fail("uso: qa-errors list <carpeta> [--card <id>]")
            loader = None
            if "card" in o:
                cfg = load_config()
                loader = lambda: json.loads(_qa_run_connector(cfg, "card-comments", [o["card"]]))
            res = qa_errors.read_card_errors(REPO_ROOT, pos[0], loader)
            print(json.dumps(res, indent=2, ensure_ascii=False))
        elif sub == "add":
            pos, o = _qa_opts(rest, {"evidence", "source", "card"})
            if len(pos) != 2:
                _qa_fail('uso: qa-errors add <carpeta> "<descripción>" [--evidence X] [--source X] [--card <id>]')
            err = qa_errors.add_error(REPO_ROOT, pos[0], pos[1], o.get("evidence", "—"),
                                      o.get("source", "manual"))
            if "card" in o:
                msg = f"### ERROR-QA #{err['number']}\nFuente: {err['source']}\n{err['description']}"
                try:
                    _qa_run_connector(load_config(), "comment-card", [o["card"], msg])
                except (Exception, SystemExit) as e:
                    print(f"AVISO: no se pudo reflejar el error como comentario: {e}", file=sys.stderr)
            print(json.dumps(err, indent=2, ensure_ascii=False))
        elif sub == "set-status":
            if len(rest) != 3 or not rest[1].isdigit():
                _qa_fail("uso: qa-errors set-status <carpeta> <n> <estado>")
            print(json.dumps(qa_errors.set_status(REPO_ROOT, rest[0], int(rest[1]), rest[2]),
                             indent=2, ensure_ascii=False))
        elif sub == "import-xlsx":
            if len(rest) != 2:
                _qa_fail("uso: qa-errors import-xlsx <carpeta> <xlsx>")
            folder, xlsx = rest
            if not os.path.isfile(xlsx):
                _qa_fail(f"no existe el archivo {xlsx}")
            known = {e["source"] for e in qa_errors.read_errors(REPO_ROOT, folder)}
            added = []
            for row in _read_xlsx_fallas(xlsx):
                source = f"QA Consultor (fila {row.get('numero')})"
                if source in known:
                    continue
                desc = " — ".join(str(row[k]) for k in ("prueba", "ruta") if row.get(k)) \
                    or f"Falla en la fila {row.get('numero')}"
                added.append(qa_errors.add_error(REPO_ROOT, folder, desc,
                                                 str(row.get("comentarios") or "—"), source))
                known.add(source)
            print(json.dumps({"added": added, "count": len(added)}, indent=2, ensure_ascii=False))
        else:
            _qa_fail(f"subcomando desconocido: {sub}")
    except qa_errors.QAErrorsError as e:
        _qa_fail(str(e))


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("uso: kanban_api.py <comando> [args]\ncomandos: " + ", ".join(COMMANDS))
        print('\nitem-update usa sintaxis key=value (NUNCA flags --campo):\n'
              '  kanban_api.py item-update 704 "title=..." percent=100 is_done=true\n'
              f"campos válidos: {', '.join(sorted(_ITEM_UPDATE_FIELDS))}")
        sys.exit(0)
    cmd = sys.argv[1]
    if cmd == "profile":
        cmd_profile(sys.argv[2:])
        return
    if cmd == "qa-errors":
        cmd_qa_errors(sys.argv[2:])
        return
    if cmd not in COMMANDS:
        die(f"comando desconocido: {cmd}. Use --help.")
    cfg = load_config()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from board_connector import get_connector
    get_connector(cfg).run(cmd, sys.argv[2:])


if __name__ == "__main__":
    main()
