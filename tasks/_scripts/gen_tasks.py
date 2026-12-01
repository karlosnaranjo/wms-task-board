#!/usr/bin/env python3
"""Genera las tareas de un plan aprobado: un .md por TASK en tasks/<plan>/ y, en el Kanban,
un checklist por sprint y un ítem por tarea (escribe 'Kanban checklist item: <id>' en cada .md).

uso: gen_tasks.py <card_id> plan/<PLAN>.md [--dry-run] [--force] [--items 1=571,2=572,...]
  --force: crear aunque el plan incumpla el tamaño de tareas (DEC-007; por defecto se aborta)
  --items: ítems de checklist que YA existen en el Kanban (N=id): solo escribe los .md y no crea nada en el board.
Correr desde task-board/. Idempotente: si un .md de tarea ya tiene id de ítem, no lo vuelve a crear.
"""
import json
import os
import re
import subprocess
import sys

KANBAN = ".claude/skills/kanban-orchestrator/scripts/kanban_api.py"


def api(*args):
    out = subprocess.run([sys.executable, KANBAN, *args], check=True, capture_output=True, text=True).stdout
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


def find_id(r):
    if isinstance(r, dict):
        if isinstance(r.get("id"), int):
            return r["id"]
        for k in ("data", "checklist", "item", "checklist_item"):
            if k in r:
                v = find_id(r[k])
                if v:
                    return v
    sys.exit(f"respuesta sin id: {r}")


def slugify(s, n=60):
    s = s.lower()
    for a, b in zip("áéíóúüñ", "aeiouun"):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:n].rstrip("-")


MAX_CLAUDE_TASKS = 8      # = sprint_budget.size_gate.max_claude_tasks
MAX_ALLOWED_PATHS = 8     # entradas en "Archivos permitidos" (~6 archivos + spec)
MAX_CONTEXT_CHARS = 4500  # el Contexto de una tarea (~1.100 tokens)


def check_sizes(tasks):
    """Tamaño de tareas (DEC-007): una tarea cabe en ~25 llamadas si toca pocos archivos y su contexto es corto."""
    out = []
    claude = [t for t in tasks if not re.search(r"^Executor type:\s*(?!claude)\S", t["body"], re.M)]
    if len(claude) > MAX_CLAUDE_TASKS:
        out.append(f"{len(claude)} tareas claude (máximo {MAX_CLAUDE_TASKS}): partir la tarjeta en tarjetas hijas")
    for t in claude:
        m = re.search(r"^Archivos permitidos:(.*(?:\n(?!#|\S+:).*)*)", t["body"], re.M)
        paths = re.findall(r"`([^`]+)`", m.group(1)) if m else []
        if len(paths) > MAX_ALLOWED_PATHS:
            out.append(f"{t['id']}: {len(paths)} rutas permitidas (máximo {MAX_ALLOWED_PATHS}): partir la tarea")
        c = re.search(r"^## Contexto\s*\n(.*?)(?=^## |\Z)", t["body"], re.M | re.S)
        if c and len(c.group(1)) > MAX_CONTEXT_CHARS:
            out.append(f"{t['id']}: Contexto de {len(c.group(1))} caracteres (máximo {MAX_CONTEXT_CHARS}): partir la tarea")
    return out


def main():
    card, plan_path = sys.argv[1], sys.argv[2]
    dry = "--dry-run" in sys.argv
    known = {}
    if "--items" in sys.argv:
        for pair in sys.argv[sys.argv.index("--items") + 1].split(","):
            n_, i_ = pair.split("=")
            known[n_.strip()] = i_.strip()
    plan_name = os.path.splitext(os.path.basename(plan_path))[0]
    text = open(plan_path, encoding="utf-8").read()
    det = text.split("## Detalle de tareas", 1)[1]
    det = re.split(r"\n## (?!#)", det, maxsplit=1)[0]
    blocks = re.split(r"\n(?=### TASK-)", det)
    tasks = []
    for b in blocks:
        m = re.match(r"### (TASK-(\d+)) — (.+)", b.strip())
        if not m:
            continue
        tid, n, title = m.group(1), m.group(2), m.group(3).strip()
        body = b.strip().split("\n", 1)[1] if "\n" in b.strip() else ""
        sprint = re.search(r"^Sprint:\s*(.+)$", body, re.M)
        sprint = sprint.group(1).strip() if sprint else "Sprint 1"
        body = re.sub(r"^##### ", "### ", body, flags=re.M)
        body = re.sub(r"^#### ", "## ", body, flags=re.M)
        tasks.append(dict(id=tid, n=n, title=title, body=body, sprint=sprint))
    if not tasks:
        sys.exit("no encontré tareas en '## Detalle de tareas'")
    problems = check_sizes(tasks)
    for pr in problems:
        print("AVISO tamaño:", pr, file=sys.stderr)
    if problems and not dry and "--force" not in sys.argv:
        sys.exit("El plan no cumple el tamaño de tareas (DEC-007): partir las tareas o la tarjeta; "
                 "si se acepta así, repetir con --force.")
    folder = os.path.join("tasks", plan_name)
    os.makedirs(folder, exist_ok=True)
    checklists = {}
    for t in tasks:
        path = os.path.join(folder, f"{t['id']}-{slugify(t['title'])}.md")
        existing = [f for f in os.listdir(folder) if f.startswith(t["id"] + "-")]
        if existing:
            path = os.path.join(folder, existing[0])
            cur = open(path, encoding="utf-8").read()
            if re.search(r"Kanban checklist item:\s*\d+", cur):
                print(f"{t['id']}: ya existe con ítem ({path})")
                continue
        item_id = known.get(t["n"], "—")
        if not dry and t["n"] not in known:
            if t["sprint"] not in checklists:
                r = api("checklist", card, t["sprint"])
                checklists[t["sprint"]] = find_id(r)
            r = api("checklist-item", str(checklists[t["sprint"]]), f"{t['id']} — {t['title']}")
            item_id = find_id(r)
        head, rest = t["body"], ""
        # Insertar Plan + ítem tras el bloque de campos (antes del primer '## ')
        parts = re.split(r"\n(?=## )", t["body"], maxsplit=1)
        head = parts[0].rstrip()
        rest = parts[1] if len(parts) > 1 else ""
        if "Started at:" not in head:
            head += "\nStarted at: —\nCompleted at: —"
        head += f"\nPlan: {plan_name} (`plan/{plan_name}.md`)\nKanban checklist item: {item_id}"
        content = f"# {t['id']} — {t['title']}\n\n{head}\n\n{rest.rstrip()}\n\n## Historial\n"
        if not dry:
            open(path, "w", encoding="utf-8").write(content)
            if known.get(t["n"]):
                api("item-update", known[t["n"]], f"title={t['id']} — {t['title']}", "percent=0", "is_done=false")
        print(f"{t['id']}: {path} (sprint '{t['sprint']}', ítem {item_id})")


if __name__ == "__main__":
    main()
