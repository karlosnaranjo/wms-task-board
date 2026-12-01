#!/usr/bin/env python3
"""Helper de configuración para la ejecución de Sprint en worktrees.

Lee el bloque `sprint_execution` de config.local.json (raíz de este repo), lo
valida y lo expone a create_worktree.sh / remove_worktree.sh / worktree_status.sh /
cleanup_worktrees.sh. Solo stdlib. NUNCA hardcodea rutas: todo viene de
config.local.json (plantilla: config.example.json).

Guard de activación: `sprint_execution.flags.enabled` debe ser `true`. Apagado por defecto
en este proyecto — hasta que el usuario confirme explícitamente activarlo y alguien
ponga ese flag en `config.local.json`, TODOS los subcomandos de este script (incluido
`wtroot`, del que dependen los demás scripts del mecanismo) abortan. Esto evita que un
barrido empiece a crear worktrees solo por haber leído la propuesta en CLAUDE.md/SKILL.md.

Subcomandos:
  config             → vuelca el bloque sprint_execution validado (JSON)
  wtroot             → ruta absoluta de la raíz de worktrees de Sprint (.dev-wt)
  repo-path <repo>   → ruta local absoluta de <repo> (debe existir como repo git, hermano
                       de este repo; <repo> debe estar en el mapa 'repos' raíz)
  max-parallel       → entero, sprint_execution.max_parallel_cards
"""
import json
import os
import sys

# Raíz del repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/kanban-orchestrator/scripts/sprint_config.py)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")
# Los servicios son hermanos de este repo
SERVICES_ROOT = os.path.dirname(REPO_ROOT)


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        die(f"No existe {CONFIG_PATH}. Copia config.example.json a config.local.json y complétalo.")
    with open(CONFIG_PATH) as f:
        cfg = json.load(f)

    se = cfg.get("sprint_execution")
    if not se:
        die("config.local.json no tiene el bloque sprint_execution (ver config.example.json).")
    for k in ("worktree_root", "max_parallel_cards", "flags"):
        if k not in se:
            die(f"sprint_execution.{k} falta en config.local.json.")
    if not se["flags"].get("enabled"):
        die(
            "sprint_execution.flags.enabled es false — el mecanismo de worktrees de Sprint "
            "está apagado por defecto en este proyecto. No se puede usar hasta que el "
            "usuario confirme explícitamente activarlo y alguien ponga "
            "sprint_execution.flags.enabled=true en config.local.json.",
            code=9,
        )
    if not isinstance(se["max_parallel_cards"], int) or se["max_parallel_cards"] < 1:
        die("sprint_execution.max_parallel_cards debe ser un entero >= 1.")
    if not cfg.get("repos"):
        die("config.local.json no tiene el mapa 'repos' (ver config.example.json).")
    return cfg, se


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("config", "wtroot", "repo-path", "max-parallel"):
        die("Uso: sprint_config.py config|wtroot|repo-path <repo>|max-parallel")
    cfg, se = load_config()
    cmd = args[0]
    if cmd == "config":
        print(json.dumps(se, indent=2, ensure_ascii=False))
    elif cmd == "wtroot":
        print(os.path.join(SERVICES_ROOT, se["worktree_root"]))
    elif cmd == "max-parallel":
        print(se["max_parallel_cards"])
    elif cmd == "repo-path":
        if len(args) != 2:
            die("Uso: sprint_config.py repo-path <repo>")
        repo = args[1]
        if repo not in cfg["repos"]:
            die(
                f"'{repo}' no está en el mapa 'repos' de config.local.json. "
                f"Repos conocidos: {', '.join(cfg['repos'])}."
            )
        path = os.path.join(SERVICES_ROOT, repo)
        if not os.path.isdir(os.path.join(path, ".git")):
            die(f"{repo} no existe como repo git en {path}.")
        print(path)


if __name__ == "__main__":
    main()
