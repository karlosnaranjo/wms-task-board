#!/usr/bin/env python3
"""Ajustes de liberación con precedencia perfil -> config -> valor actual.

Solo biblioteca estándar. Resuelve `delete_merged_branches` y `version_mode`:
- `release.*` de `project-profile.json` (env `KANBAN_PROFILE`) si está definido;
- si no, `version_mode` = `per_repo` solo cuando `config.local.json` ->
  `liberar_version.flags.unified_version` es `false`; en otro caso `unified`;
- `delete_merged_branches` = `false` por omisión.

Uso: release_settings.py show | delete-branches | version-mode
Perfil ilegible: mensaje a stderr y exit 2.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "kanban-orchestrator", "scripts")))
import project_profile  # noqa: E402

_LOAD = object()


def load_config(path=None):
    """Config local o `{}` si no existe o no se puede leer (valor actual por omisión)."""
    path = path or CONFIG_PATH
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def config_version_mode(cfg):
    lv = (cfg or {}).get("liberar_version")
    flags = lv.get("flags") if isinstance(lv, dict) else None
    if isinstance(flags, dict) and flags.get("unified_version") is False:
        return "per_repo"
    return "unified"


def resolve(cfg=None, profile=_LOAD):
    """Devuelve `{delete_merged_branches, version_mode}`. `profile` None/{} = sin perfil."""
    if cfg is None:
        cfg = load_config()
    if profile is _LOAD:
        profile = project_profile.load_profile()
    release = (profile or {}).get("release")
    if not isinstance(release, dict):
        release = {}
    delete = release.get("delete_merged_branches")
    mode = release.get("version_mode")
    return {
        "delete_merged_branches": delete if isinstance(delete, bool) else False,
        "version_mode": mode if mode in project_profile.VERSION_MODES else config_version_mode(cfg),
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd not in ("show", "delete-branches", "version-mode"):
        print("Uso: release_settings.py show | delete-branches | version-mode", file=sys.stderr)
        return 1
    try:
        s = resolve()
    except project_profile.ProfileError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    if cmd == "show":
        print(json.dumps(s))
    elif cmd == "delete-branches":
        print("true" if s["delete_merged_branches"] else "false")
    else:
        print(s["version_mode"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
