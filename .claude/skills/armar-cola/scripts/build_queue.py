#!/usr/bin/env python3
"""build_queue.py — soporte determinista del skill /armar-cola (arma el JSON de una cola para run_queue.py).

Misma copia en once11/task-board y factory/task-board (todo se resuelve relativo a este archivo y a run_queue.REPOS).

Subcomandos (todos imprimen JSON, salvo `write`, que además deja el archivo):
  list                      tarjetas con tag `Version` (o `Versión`), no archivadas, fuera de Liberado y SIN tag `Stand By`,
                            ordenadas por columna del Kanban (Backlog → Sprint → En Desarrollo → Por Probar → Pruebas
                            Erróneas → Pruebas OK) y, dentro de cada columna, por número. Trae si ya está fusionada a main.
  evidence NUM [NUM ...]    por cada tarjeta elegida: repos que sugiere el título, fragmentos de su descripción que hablan
                            de dependencias, el plan si existe, las otras tarjetas elegidas que menciona y `compatibilidad` (solapes con
                            ramas aún sin fusionar a main y funciones que otra rama retiró y esta usa). NO decide.
  write --name N --cards NUM,NUM,... [--repos JSON] [--depends JSON] [--external JSON] [--max-parallel N] [--note TXT] [--force]
                            --cards en el orden de prioridad; --repos {"NUM": ["back","front"]}; --depends {"NUM": ["NUM2"]};
                            --external {"NUM2": <id>} (tarjetas ya hechas o de otra serie de las que depende alguna).
                            Valida con la misma validación del runner y escribe tasks/_queues/<N>.json; corre --dry-run.
Solo stdlib; reutiliza tasks/_scripts/run_queue.py y kanban_api.py.
"""
import argparse
import contextlib
import html
import io
import json
import os
import re
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
TB = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(TB, "tasks", "_scripts"))
sys.path.insert(0, os.path.join(TB, ".claude", "skills", "kanban-orchestrator", "scripts"))
import run_queue as R  # noqa: E402
import compat  # noqa: E402
import board_connector as BC  # noqa: E402

KEYWORDS = re.compile(r"(?i)depend|prerreq|prerrequisit|junt[ao]s|despu[eé]s de|antes de|requiere|necesita|se libera|base branch")
COLUMN_ORDER = ["backlog", "sprint", "en desarrollo", "por probar", "pruebas erroneas", "pruebas ok"]


def norm(s):
    return unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower().strip()


def out(obj):
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def strip_html(s):
    s = re.sub(r"(?i)</(p|li|ul|ol|h\d|div)>|<br\s*/?>", "\n", s or "")
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(re.sub(r"[ \t]+", " ", s)).strip()


def column_rank(name):
    n = norm(name)
    return COLUMN_ORDER.index(n) if n in COLUMN_ORDER else len(COLUMN_ORDER)


def number_key(num):
    m = re.match(r"^(.*?)(\d+)$", str(num or ""))
    return (m.group(1), int(m.group(2))) if m else (str(num or ""), 0)


def _run_json(conn, operation, args):
    """Ejecuta una operación del conector y devuelve su salida JSON (las operaciones imprimen en stdout)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        conn.run(operation, args)
    return json.loads(buf.getvalue() or "null")


def board_cards():
    cfg = R.load_json(os.path.join(TB, "config.local.json"), {})
    conn = BC.get_connector(cfg)
    rows = []
    for k in _run_json(conn, "cards", []) or []:  # ya excluye archivadas y columnas Liberado/Archivado
        card = _run_json(conn, "card", [str(k["id"])]) or {}
        rows.append({"id": k["id"], "number": k.get("number"), "title": k.get("title") or "", "column": k.get("column"),
                     "tags": k.get("tags") or [], "description": card.get("description") or ""})
    return cfg, rows


def version_rows():
    cfg, rows = board_cards()
    keep = []
    for r in rows:
        tags = {norm(t) for t in r["tags"]}
        if "version" not in tags:          # solo las planeadas para la próxima versión
            continue
        if "stand by" in tags:             # en pausa a propósito: nunca se ofrecen para una cola
            continue
        keep.append(r)
    keep.sort(key=lambda r: (column_rank(r["column"]), number_key(r["number"]), r["id"]))
    return cfg, keep


class _Probe:
    """Reutiliza la comprobación por git del runner (rama fusionada a origin/main) sin armar una cola."""
    branch_state = R.Queue.branch_state
    is_merged = R.Queue.is_merged

    def __init__(self, cards):
        self.cards = cards

    def card_id(self, n):
        return self.cards[n]["id"]


def cmd_list(_):
    _cfg, rows = version_rows()
    probe = _Probe({r["number"]: r for r in rows if r["number"]})
    res = []
    for r in rows:
        merged = bool(r["number"]) and probe.is_merged(r["number"])
        hint = re.findall(r"\(([a-z+ ]+)\)\s*$", r["title"])
        res.append({"number": r["number"], "id": r["id"], "title": r["title"], "column": r["column"], "tags": r["tags"],
                    "repos_hint": [x.strip() for x in hint[0].split("+")] if hint else [],
                    "merged_to_main": merged})
    out(res)


def plan_for(card_id):
    for sub in ("plan", os.path.join("plan", "completed")):
        d = os.path.join(TB, sub)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if f.endswith(".md") and os.path.isfile(p):
                with open(p, errors="ignore") as fh:
                    head = fh.read(4000)
                if re.search(rf"(?im)^\s*Kanban card:\s*{card_id}\b", head):
                    return p, head
    return None, ""


def cmd_evidence(a):
    _cfg, rows = board_cards()
    by_num = {r["number"]: r for r in rows if r["number"]}
    by_id = {r["id"]: {"title": r["title"], "column": r["column"]} for r in rows}
    res = []
    for n in a.numbers:
        r = by_num.get(n)
        if not r:
            res.append({"number": n, "error": "no está en el tablero"})
            continue
        desc = strip_html(r["description"])
        path, head = plan_for(r["id"])
        hay = (desc + "\n" + head).lower()
        mentions = [m for m in a.numbers if m != n and m.lower() in hay]
        hint = re.findall(r"\(([a-z+ ]+)\)\s*$", r["title"])
        own = {}
        for repo in R.REPOS:                       # rama propia si la tarjeta ya se desarrolló
            d = os.path.join(R.ROOT, repo)
            if os.path.isdir(d):
                _, o, _ = R.sh(["git", "branch", "-r", "--list", f"origin/feature/{n}-{r['id']}-*"], cwd=d)
                if o.strip():
                    own[repo] = o.splitlines()[0].strip()
        res.append({"number": n, "id": r["id"], "title": r["title"], "column": r["column"],
                    "repos_hint": [x.strip() for x in hint[0].split("+")] if hint else [],
                    "plan": os.path.relpath(path, TB) if path else None, "menciona_a": mentions,
                    "fragmentos_de_dependencia": [ln.strip()[:400] for ln in re.split(r"\n+", desc) if KEYWORDS.search(ln)][:6],
                    "compatibilidad": compat.check_card({"id": r["id"]}, desc + "\n" + head, R.REPOS, R.ROOT, by_id, own_branches=own)})
    out(res)


def cmd_write(a):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", a.name):
        sys.exit("--name: solo letras, números, '-' y '_' (máx. 30).")
    nums = [x.strip() for x in a.cards.split(",") if x.strip()]
    _cfg, rows = board_cards()
    by_num = {r["number"]: r for r in rows if r["number"]}
    repos = json.loads(a.repos or "{}")
    depends = json.loads(a.depends or "{}")
    q = {"name": a.name, "max_parallel": a.max_parallel, "context_note": a.note or "", "order": nums, "cards": []}
    ext = json.loads(a.external or "{}")
    if ext:
        q["external"] = {k: int(v) for k, v in ext.items()}
    missing = [n for n in nums if n not in by_num]
    if missing:
        sys.exit(f"No están en el tablero: {', '.join(missing)}")
    for n in nums:
        r = by_num[n]
        hint = re.findall(r"\(([a-z+ ]+)\)\s*$", r["title"])
        rp = repos.get(n) or ([x.strip() for x in hint[0].split("+")] if hint else [])
        q["cards"].append({"number": n, "id": r["id"], "repos": rp, "depends": depends.get(n, [])})
    cfg = R.load_json(os.path.join(TB, "config.local.json"), {})
    errs = R.validate(json.loads(json.dumps(q)), int(cfg.get("sprint_budget", {}).get("size_gate", {}).get("max_repos_touched", 2)))
    if errs:
        out({"ok": False, "errores": errs})
        sys.exit(2)
    path = os.path.join(TB, "tasks", "_queues", f"{a.name}.json")
    if os.path.exists(path) and not a.force:
        sys.exit(f"Ya existe {path} (usa otro nombre o --force). "
                 + ("Tiene estado de una corrida anterior." if os.path.exists(path.replace(".json", ".state.json")) else ""))
    R.save_json(path, q)
    rc, dry, err = R.sh(["python3", os.path.join(TB, "tasks", "_scripts", "run_queue.py"), "--queue", path, "--dry-run"], cwd=TB, timeout=300)
    out({"ok": rc == 0, "path": path,
         "run": f"cd {TB} && python3 tasks/_scripts/run_queue.py --queue tasks/_queues/{a.name}.json",
         "run_background": f"cd {TB} && mkdir -p tasks/_logs && nohup python3 tasks/_scripts/run_queue.py --queue tasks/_queues/{a.name}.json "
                           f"> tasks/_logs/{a.name}.out 2>&1 &",
         "dry_run": dry if rc == 0 else (err or dry)})


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("list").set_defaults(f=cmd_list)
    e = sp.add_parser("evidence")
    e.add_argument("numbers", nargs="+")
    e.set_defaults(f=cmd_evidence)
    w = sp.add_parser("write")
    w.add_argument("--name", required=True)
    w.add_argument("--cards", required=True)
    w.add_argument("--repos")
    w.add_argument("--depends")
    w.add_argument("--external")
    w.add_argument("--note")
    w.add_argument("--max-parallel", type=int, default=2)
    w.add_argument("--force", action="store_true")
    w.set_defaults(f=cmd_write)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
