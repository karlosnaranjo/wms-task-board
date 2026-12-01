#!/usr/bin/env python3
"""Crea la carpeta de un task-board nuevo con perfil válido y archivos base.

Uso: new_project.py --dest DIR --key KEY [--name N] [--connector files|admin] [--repos back,front]
     [--integration-branch develop] [--main-branch main] [--version-mode unified|per_repo] [--tag-prefix v]
Nunca pisa nada: --dest debe no existir o estar vacío (si no, exit 2).
"""
import argparse
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine_sync  # noqa: E402
import project_profile  # noqa: E402

KEY_RE = re.compile(r"^[a-z0-9-]+$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TEMPLATES = ("plan/_template_plan.md", "tasks/_template.md")


class NewProjectError(Exception):
    pass


def _root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", "..", ".."))


TODO_MANUAL = (
    "TODO-MANUAL 1. Crear los repos remotos y clonarlos junto al task-board.",
    "TODO-MANUAL 2. Primera tarea de cada repo: CLAUDE.md índice + docs/.",
    "TODO-MANUAL 3. Crear config.local.json desde la config de ejemplo y conectar el Kanban (o llenar board/ si el conector es files).",
    "TODO-MANUAL 4. Preparar el servidor de trabajo (Docker/Postgres).",
    "TODO-MANUAL 5. Declarar environments.test en el perfil cuando exista servidor de pruebas.",
    "TODO-MANUAL 6. Instalar el agente de trabajo (agent/, ver docs/agente-de-trabajo.md).",
    "TODO-MANUAL 7. Sembrar datos de prueba.",
    "TODO-MANUAL 8. Recorrer una tarjeta real de principio a fin.",
)


def _parser():
    p = argparse.ArgumentParser(prog="new_project.py", description=__doc__.splitlines()[0])
    p.add_argument("--dest", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--name")
    p.add_argument("--connector", choices=project_profile.CONNECTORS, default="files")
    p.add_argument("--repos", default="back,front")
    p.add_argument("--integration-branch", default="develop")
    p.add_argument("--main-branch", default="main")
    p.add_argument("--version-mode", choices=project_profile.VERSION_MODES, default="unified")
    p.add_argument("--tag-prefix", default="v")
    p.add_argument("--engine-source")
    p.add_argument("--engine-ref")
    return p


def _profile(a, name):
    board = {"connector": a.connector}
    if a.connector == "files":
        board["files"] = {"dir": "board"}
    return {
        "schema_version": project_profile.SCHEMA_VERSION,
        "project": {"key": a.key, "name": name},
        "board": board,
        "stages": {"used": list(project_profile.STAGE_KEYS)},
        "branches": {"main": a.main_branch, "integration": a.integration_branch},
        "environments": {"test": None, "production": None},
        "release": {"delete_merged_branches": False, "version_mode": a.version_mode,
                    "tag_prefix": a.tag_prefix},
    }


def _repos_md(name, repos):
    rows = ["| Repo | Rol |", "|---|---|", f"| `task-board` | Coordinación de {name} (planes, tareas, QA) |"]
    rows += [f"| `{r}` | Código de producto |" for r in repos]
    return (f"# REPOS — {name}\n\n" + "\n".join(rows) + "\n\n## Checklist de repo nuevo\n\n"
            + "".join(f"- [ ] `{r}`: la primera tarea es `/init` (`CLAUDE.md` como índice + `docs/`)\n"
                      for r in repos))


def _claude_md(name):
    return (f"# CLAUDE.md — {name}\n\nRepo de **coordinación** de {name}: planes, tareas, QA y decisiones. "
            "Sin código de producto.\n\nCómo dar de alta y operar el proyecto: "
            "[`docs/receta-de-alta.md`](docs/receta-de-alta.md).\n\n"
            "## Regla de repo nuevo\n\nLa primera tarea de todo repo nuevo es `/init`: `CLAUDE.md` como "
            "índice corto y una carpeta `docs/`.\n")


def build(args):
    key = args.key
    if not KEY_RE.match(key or ""):
        raise NewProjectError(f"key inválido {key!r}: use minúsculas, dígitos y guiones")
    repos = [r.strip() for r in args.repos.split(",") if r.strip()]
    for r in repos:
        if not REPO_RE.match(r):
            raise NewProjectError(f"nombre de repo inválido {r!r}")
    name = args.name or key.capitalize()
    dest = os.path.abspath(args.dest)
    if os.path.exists(dest) and (not os.path.isdir(dest) or os.listdir(dest)):
        raise NewProjectError(f"el destino {dest} existe y no está vacío")
    profile = _profile(args, name)
    errs = project_profile.validate_profile(profile)
    if errs:
        raise NewProjectError("perfil inválido: " + "; ".join(errs))

    files = {
        project_profile.PROFILE_FILE: json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
        "REPOS.md": _repos_md(name, repos),
        "CLAUDE.md": _claude_md(name),
        "DECISIONS.md": "# DECISIONS\n",
        "RISKS.md": "# RISKS\n",
        "BLOCKED_TASKS.md": "# BLOCKED_TASKS\n",
        ".gitignore": "config.local.json\n.dev-wt/\n.release-wt/\n__pycache__/\n",
        "plan/completed/.gitkeep": "",
        "tasks/.gitkeep": "",
        "qa/.gitkeep": "",
    }
    if args.connector == "files":
        files["board/.gitkeep"] = ""
    root = _root()
    for t in TEMPLATES:
        src = os.path.join(root, t)
        if os.path.isfile(src):
            with open(src, encoding="utf-8") as f:
                files[t] = f.read()
        else:
            print(f"AVISO: falta la plantilla {t}; se omite", file=sys.stderr)

    created = []
    for rel, content in files.items():
        path = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        created.append(path)
    return created


def main(argv=None):
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        created = build(args)
    except NewProjectError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for p in created:
        print(f"CREATED {p}")
    code = 0
    if args.engine_source:
        argv_sync = ["--root", args.dest, "--source", args.engine_source]
        if args.engine_ref:
            argv_sync += ["--ref", args.engine_ref]
        code = engine_sync.main(argv_sync + ["sync", "--apply"])
    else:
        print(f"NEXT engine_sync.py --root {args.dest} --source <fuente> sync --apply")
    for line in TODO_MANUAL:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
