#!/usr/bin/env python3
"""Revisa la documentación de los repos de servicio (regla "Documentación de cada repo" de
task-board/CLAUDE.md).

- `<repo>/CLAUDE.md` no pasa de 300 líneas (es un índice).
- Cada `<repo>/docs/**/*.md` no pasa de 600 líneas (si se pasa, se parte con el mismo prefijo).
- Ni el índice ni los docs llevan IDs de tarjeta/tarea/plan ni fechas (eso va en el commit,
  CHANGELOG.md y plan/completed/).

Uso:
  check_docs_size.py                 # revisa back, front, app y web junto a task-board
  check_docs_size.py back front      # solo esos repos
  check_docs_size.py --root <ruta>   # raíz del workspace distinta (ej. un worktree)

Sale con código 1 si encuentra algo; imprime cada hallazgo en una línea.
"""
import os
import re
import sys

MAX_INDEX = 300
MAX_DOC = 600
REPOS = ["back", "front", "app", "web"]
CARD_ID = re.compile(r"\b(?:TASK|CARD|FIX|REM|DIS|ENT|NOT|APP|WEB|REG|SEG|VID|ALI|F\d)-\d{1,3}[A-Z]?(?:-\d+)?\b")
DATE = re.compile(r"\b20\d\d-[01]\d-[0-3]\d\b")
FENCE = re.compile(r"^\s*```")


def default_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", "..", "..", ".."))


def scan(path, max_lines):
    problems = []
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    if len(lines) > max_lines:
        problems.append(f"{path}: {len(lines)} líneas (tope {max_lines})")
    in_code = False
    for n, line in enumerate(lines, 1):
        if FENCE.match(line):
            in_code = not in_code
            continue
        if in_code:
            continue
        for rx, what in ((CARD_ID, "ID de tarjeta/tarea"), (DATE, "fecha")):
            m = rx.search(line)
            if m:
                problems.append(f"{path}:{n}: {what} «{m.group(0)}»")
    return problems


def main(argv):
    root = default_root()
    repos = []
    i = 0
    while i < len(argv):
        if argv[i] == "--root":
            root = os.path.abspath(argv[i + 1])
            i += 2
            continue
        repos.append(argv[i])
        i += 1
    repos = repos or REPOS
    problems = []
    for repo in repos:
        base = os.path.join(root, repo)
        if not os.path.isdir(base):
            continue
        index = os.path.join(base, "CLAUDE.md")
        if os.path.isfile(index):
            problems += scan(index, MAX_INDEX)
        docs = os.path.join(base, "docs")
        for dirpath, _, files in os.walk(docs):
            for f in sorted(files):
                if f.endswith(".md"):
                    problems += scan(os.path.join(dirpath, f), MAX_DOC)
    for p in problems:
        print(p)
    if problems:
        print(f"\n{len(problems)} hallazgo(s). Corregir antes de commitear (regla 'Documentación de cada repo').")
        return 1
    print("Documentación dentro de la regla.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
