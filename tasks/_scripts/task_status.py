#!/usr/bin/env python3
"""Marca el avance de una tarea en su .md y en su KanbanChecklistItem a la vez.

uso:
  task_status.py [--dir <carpeta de tareas>] start   <N>
  task_status.py [--dir <carpeta de tareas>] done    <N> <sha7>
  task_status.py [--dir <carpeta de tareas>] blocked <N> "<motivo>"

--dir tasks/<ID-DEL-PLAN>-<slug> es obligatorio (carpeta de tareas de la tarjeta). Lee el título de la tarea de la primera línea
del .md ("# TASK-N — Título") y el id del ítem de "Kanban checklist item: <id>".
Después hay que commitear/pushear el task-board (solo los archivos propios).
"""
import datetime
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KANBAN = os.path.abspath(os.path.join(HERE, "..", "..", ".claude", "skills",
                                      "kanban-orchestrator", "scripts", "kanban_api.py"))


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def main():
    args = sys.argv[1:]
    tasks_dir = None
    if args[:1] == ["--dir"]:
        tasks_dir = os.path.abspath(args[1])
        args = args[2:]
    if tasks_dir is None or len(args) < 2 or args[0] not in ("start", "done", "blocked"):
        die(__doc__)
    action, n = args[0], args[1]
    extra = args[2] if len(args) > 2 else ""
    if action in ("done", "blocked") and not extra:
        die(f"{action} necesita {'el sha7' if action == 'done' else 'el motivo'}")

    files = glob.glob(os.path.join(tasks_dir, f"TASK-{n}-*.md"))
    if len(files) != 1:
        die(f"no encuentro un único TASK-{n}-*.md en {tasks_dir}: {files}")
    path = files[0]
    text = open(path, encoding="utf-8").read()
    title = text.splitlines()[0].lstrip("# ").strip()
    m = re.search(r"Kanban checklist item:\s*(\d+)", text)
    if not m:
        die(f"{path} no tiene 'Kanban checklist item: <id>'")
    item = m.group(1)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if action == "start":
        kv = [f"title={title} — IN PROGRESS"]
        text = re.sub(r"^Status: .*$", "Status: IN_PROGRESS", text, count=1, flags=re.M)
        text = re.sub(r"^Started at: .*$", f"Started at: {now}", text, count=1, flags=re.M)
        hist = f"- {now} — Claude — IN PROGRESS"
    elif action == "done":
        kv = [f"title={title} — READY FOR REVIEW — commit {extra} — 100%", "percent=100", "is_done=true"]
        text = re.sub(r"^Status: .*$", "Status: READY_FOR_REVIEW", text, count=1, flags=re.M)
        text = re.sub(r"^Completed at: .*$", f"Completed at: {now}", text, count=1, flags=re.M)
        text = re.sub(r"^- \[ \] ", "- [x] ", text, flags=re.M)
        hist = f"- {now} — Claude — READY FOR REVIEW — commit {extra}"
    else:
        kv = [f"title={title} — BLOCKED"]
        text = re.sub(r"^Status: .*$", "Status: BLOCKED", text, count=1, flags=re.M)
        hist = f"- {now} — Claude — BLOCKED — {extra}"

    text = text.rstrip("\n") + "\n" + hist + "\n"
    subprocess.run([sys.executable, KANBAN, "item-update", item, *kv], check=True,
                   stdout=subprocess.DEVNULL)
    open(path, "w", encoding="utf-8").write(text)
    orq = os.path.join(tasks_dir, "ORQUESTACION.md")
    if os.path.exists(orq):
        st = {"start": "IN_PROGRESS", "done": "READY_FOR_REVIEW", "blocked": "BLOCKED"}[action]
        o = open(orq, encoding="utf-8").read()
        def row(m):
            cells = [c.strip() for c in m.group(0).strip().strip("|").split("|")]
            cells[1] = st
            if action == "done":
                cells[2] = (cells[2] + ", " if cells[2] else "") + extra
            if action == "blocked":
                cells[3] = extra
            return "| " + " | ".join(cells) + " |"
        o = re.sub(rf"^\| TASK-{n} \|.*\|$", row, o, count=1, flags=re.M)
        open(orq, "w", encoding="utf-8").write(o)
    print(f"TASK-{n} → {action} (ítem {item}) — {os.path.relpath(path)}")


if __name__ == "__main__":
    main()
