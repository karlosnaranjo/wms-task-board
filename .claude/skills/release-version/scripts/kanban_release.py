#!/usr/bin/env python3
"""Integración Kanban del skill /release-version. Solo stdlib (urllib).

Lee config.local.json (raíz de este task-board): admin_api (URL + token del bot),
board_id, columns, y liberar_version.kanban. Mismo patrón que el resto del
orquestador — no reinventa auth ni endpoints.

Subcomandos:
  match <rama...>
      Cruza las ramas a liberar con las tarjetas del board (no archivadas). El ID de
      tarjeta se extrae del nombre de rama (convención REPOS.md):
      <tipo>/<requirement_number|CARD-<n>|<n>>-<slug>. Devuelve JSON con: matches
      (rama→tarjeta, con su columna y si está en Pruebas OK), sin_tarjeta (ramas sin
      match) y pruebas_ok_sin_rama (tarjetas en Pruebas OK que ninguna rama cubre —
      informativo: quizá se olvidó una rama). SOLO LECTURA.

  apply [--dry-run] <version X.Y.Z> <card_id...>
      Para cada tarjeta (tras confirmación del usuario en la Fase 9): antepone el
      prefijo de versión al título (idempotente: no duplica si ya lo tiene) y la mueve
      a la columna Liberado (si no está ya). ESCRIBE en el Kanban.
      Con --dry-run: solo LEE el board y reporta qué haría con cada tarjeta (título
      nuevo, columna destino) sin ejecutar ninguna escritura.

Exit codes: 1 uso/config · 2 error de API.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

# Raíz del repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/release-version/scripts/kanban_release.py)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        die(f"No existe {CONFIG_PATH}.")
    with open(CONFIG_PATH) as f:
        cfg = json.load(f)
    token = cfg.get("admin_api", {}).get("token", "")
    if not token or token.startswith("PEGAR"):
        die("config.local.json no tiene un token válido en admin_api.token.")
    lv = cfg.get("liberar_version", {})
    kb = lv.get("kanban", {})
    for k in ("pruebas_ok_column", "liberado_column", "title_prefix_template"):
        if not kb.get(k):
            die(f"liberar_version.kanban.{k} falta en config.local.json.")
    for key in (kb["pruebas_ok_column"], kb["liberado_column"]):
        if key not in cfg.get("columns", {}):
            die(f"la columna '{key}' no existe en el mapa 'columns' de config.local.json.")
    return cfg


def api(cfg, method, path, data=None):
    base = cfg["admin_api"]["base_url"].rstrip("/")
    url = f"{base}/{path.lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {cfg['admin_api']['token']}",
        "Accept": "application/json",
    }
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        die(f"{method} {path} → HTTP {e.code}: {detail}", code=2)
    except urllib.error.URLError as e:
        die(f"{method} {path} → no se pudo conectar: {e.reason}", code=2)


def unwrap(resp):
    return resp.get("data", resp) if isinstance(resp, dict) else resp


def get_board(cfg):
    b = unwrap(api(cfg, "GET", f"kanban/boards/{cfg['board_id']}"))
    cards = b.get("cards")
    if not cards:
        cards = [k for c in b.get("columns", []) for k in c.get("cards", [])]
    cols = {c["id"]: c["name"] for c in b.get("columns", [])}
    active = [k for k in cards if not (k.get("archived_at") or k.get("is_archived"))]
    return cols, active


def requirement_map(cfg):
    reqs = unwrap(api(cfg, "GET", "requirements?per_page=500"))
    out = {}
    for r in (reqs if isinstance(reqs, list) else []):
        if r.get("kanban_card_id"):
            out[r["kanban_card_id"]] = r.get("requirement_number") or str(r.get("id"))
    return out


def card_candidates(card, req_number):
    """Prefijos con los que una rama puede referirse a esta tarjeta.

    Convención observada en boards reales: el `number` de la tarjeta puede ser un
    código de sprint NO único (ej. "02-AS-2026") y el segmento siguiente de la rama
    es el ID de la tarjeta: feature/02-AS-2026-43-modulo-x → number=02-AS-2026, id=43.
    """
    cands = set()
    cid = card.get("id")
    if req_number:
        cands.add(str(req_number))
    if cid is not None:
        cands.add(f"CARD-{cid}")
        cands.add(str(cid))
        if card.get("number"):
            cands.add(f"{card['number']}-{cid}")
            cands.add(f"CARD-{card['number']}-{cid}")
    return cands


def branch_id_part(branch):
    """feature/02-AS-2026-43-modulo-x → 02-AS-2026-43-modulo-x"""
    return branch.split("/", 1)[-1]


def cmd_match(cfg, branches):
    cols, cards = get_board(cfg)
    reqs = requirement_map(cfg)
    pruebas_ok_id = cfg["columns"][cfg["liberar_version"]["kanban"]["pruebas_ok_column"]]

    matches, sin_tarjeta = [], []
    matched_card_ids = set()
    for br in branches:
        idp = branch_id_part(br)
        # Si varias tarjetas casan, gana la del candidato más específico (más largo).
        hit, hit_len = None, -1
        for card in cards:
            for cand in card_candidates(card, reqs.get(card.get("id"))):
                if (idp == cand or idp.startswith(cand + "-")) and len(cand) > hit_len:
                    hit, hit_len = card, len(cand)
        if hit:
            matched_card_ids.add(hit["id"])
            matches.append({
                "branch": br,
                "card_id": hit["id"],
                "number": hit.get("number"),
                "title": hit.get("title"),
                "description": hit.get("description"),
                "solution": hit.get("solution"),
                "column_id": hit.get("column_id"),
                "column": cols.get(hit.get("column_id")),
                "in_pruebas_ok": hit.get("column_id") == pruebas_ok_id,
                "requirement": reqs.get(hit.get("id")),
            })
        else:
            sin_tarjeta.append(br)

    pruebas_ok_sin_rama = [
        {"card_id": k["id"], "number": k.get("number"), "title": k.get("title")}
        for k in cards
        if k.get("column_id") == pruebas_ok_id and k["id"] not in matched_card_ids
    ]
    print(json.dumps({
        "matches": matches,
        "sin_tarjeta": sin_tarjeta,
        "pruebas_ok_sin_rama": pruebas_ok_sin_rama,
    }, indent=2, ensure_ascii=False))


def cmd_apply(cfg, version, card_ids, dry_run=False):
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        die(f"'{version}' no es SemVer X.Y.Z (sin prefijo v).")
    kb = cfg["liberar_version"]["kanban"]
    prefix = kb["title_prefix_template"].replace("{version}", version)
    liberado_id = cfg["columns"][kb["liberado_column"]]
    cols, cards = get_board(cfg)
    by_id = {str(k["id"]): k for k in cards}

    results = []
    for cid in card_ids:
        card = by_id.get(str(cid))
        if not card:
            results.append({"card_id": cid, "error": "no existe en el board o está archivada"})
            continue
        title = card.get("title") or ""
        renamed = False
        if not title.startswith(prefix):
            new_title = (prefix + title)[:255]
            if not dry_run:
                api(cfg, "PUT", f"kanban/cards/{cid}", {"title": new_title})
            title, renamed = new_title, True
        moved = False
        if card.get("column_id") != liberado_id:
            if not dry_run:
                api(cfg, "POST", f"kanban/cards/{cid}/move", {"to_column_id": liberado_id})
            moved = True
        results.append({
            "card_id": card["id"],
            "number": card.get("number"),
            "title": title,
            "renombrada" if not dry_run else "se_renombraria": renamed,
            "movida_a_liberado" if not dry_run else "se_moveria_a_liberado": moved,
            "columna_anterior": cols.get(card.get("column_id")),
        })
    out = {"dry_run": True, "tarjetas": results} if dry_run else results
    print(json.dumps(out, indent=2, ensure_ascii=False))


def main():
    if len(sys.argv) < 3:
        die("Uso: kanban_release.py match <rama...> | apply <version> <card_id...>")
    cfg = load_config()
    cmd = sys.argv[1]
    if cmd == "match":
        cmd_match(cfg, sys.argv[2:])
    elif cmd == "apply":
        args = sys.argv[2:]
        dry_run = "--dry-run" in args
        args = [a for a in args if a != "--dry-run"]
        if len(args) < 2:
            die("Uso: kanban_release.py apply [--dry-run] <version> <card_id...>")
        cmd_apply(cfg, args[0], args[1:], dry_run=dry_run)
    else:
        die(f"comando desconocido: {cmd}")


if __name__ == "__main__":
    main()
