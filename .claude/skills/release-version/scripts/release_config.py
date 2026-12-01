#!/usr/bin/env python3
"""Helper de configuración para el comando /release-version.

Lee el bloque `liberar_version` de config.local.json (raíz de este task-board), lo
valida y lo pone a disposición de los scripts del skill. Solo stdlib. NUNCA hardcodea rutas ni IDs:
todo viene de config.local.json (plantilla: config.example.json).

Subcomandos:
  config   → vuelca el bloque liberar_version validado (JSON)
  repos    → una línea por repo liberable, en el orden de liberación (ver ordered_repos
             más abajo — NO hay ningún orden fijo por nombre de repo, ver nota):
             nombre<TAB>ruta_local<TAB>version_files(CSV)<TAB>changelog<TAB>version_group
  settings → JSON de los ajustes de liberación resueltos (release_settings.show)
  wtroot   → ruta absoluta de la raíz de worktrees de liberación (.release-wt)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_settings  # noqa: E402
import project_profile  # noqa: E402

# Raíz del repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/release-version/scripts/release_config.py)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
# Overrides opcionales por entorno (pruebas); sin ellos, los valores de siempre.
CONFIG_PATH = os.environ.get("RELEASE_CONFIG_PATH") or os.path.join(REPO_ROOT, "config.local.json")
# Los servicios son hermanos de este task-board
SERVICES_ROOT = os.environ.get("RELEASE_SERVICES_ROOT") or os.path.dirname(REPO_ROOT)


def version_mode(cfg):
    """Modo de versión resuelto (perfil -> config -> unified). Perfil ilegible: exit 2."""
    try:
        return release_settings.resolve(cfg)["version_mode"]
    except project_profile.ProfileError as e:
        die(str(e), 2)


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        die(f"No existe {CONFIG_PATH}. Copia config.example.json a config.local.json y complétalo.")
    with open(CONFIG_PATH) as f:
        cfg = json.load(f)
    lv = cfg.get("liberar_version")
    if not lv:
        die("config.local.json no tiene el bloque liberar_version (ver config.example.json).")
    for k in ("main_branch", "tag_prefix", "worktree_root"):
        if not lv.get(k):
            die(f"liberar_version.{k} falta en config.local.json.")
    repos = lv.get("releasable_repos", {})
    if not repos:
        die("liberar_version.releasable_repos está vacío.")
    for name, meta in repos.items():
        path = os.path.join(SERVICES_ROOT, name)
        if not os.path.isdir(os.path.join(path, ".git")):
            die(f"El repo liberable {name} no existe como repo git en {path}.")
        if not meta.get("version_files"):
            die(f"liberar_version.releasable_repos.{name}.version_files está vacío.")
        if not meta.get("changelog"):
            die(f"liberar_version.releasable_repos.{name}.changelog falta.")
        if not meta.get("version_group"):
            die(f"liberar_version.releasable_repos.{name}.version_group falta.")
    kb = lv.get("kanban", {})
    for k in ("pruebas_ok_column", "liberado_column", "title_prefix_template"):
        if not kb.get(k):
            die(f"liberar_version.kanban.{k} falta en config.local.json.")
    if version_mode(cfg) == "unified":
        groups = {m["version_group"] for m in repos.values()}
        if len(groups) != 1:
            die("la versión unificada exige que todos los repos liberables compartan el mismo version_group.")
    cols = cfg.get("columns", {})
    for key in (kb["pruebas_ok_column"], kb["liberado_column"]):
        if key not in cols:
            die(f"liberar_version.kanban referencia la columna '{key}' pero no existe en el mapa 'columns'.")
    return cfg


def ordered_repos(lv):
    """Orden de liberación de los repos participantes.

    Deliberadamente NO hay ninguna lista fija de nombres de repo aquí: este
    task-board no asume qué repos de servicio libera cada proyecto. El orden es el
    orden en que las claves de `releasable_repos` aparecen en config.local.json
    (los dicts de Python preservan el orden de inserción). Si hay una dependencia
    real entre repos al liberar, quien llena config.local.json ordena las claves
    reflejándola (en Factory: `back` antes que `front`).
    """
    return list(lv["releasable_repos"].keys())


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("config", "repos", "wtroot", "settings"):
        die("Uso: release_config.py config|repos|wtroot|settings")
    if sys.argv[1] == "settings":
        try:
            s = release_settings.resolve(release_settings.load_config(CONFIG_PATH))
        except project_profile.ProfileError as e:
            die(str(e), 2)
        print(json.dumps(s))
        return
    cfg = load_config()
    lv = cfg["liberar_version"]
    cmd = sys.argv[1]
    if cmd == "config":
        print(json.dumps(lv, indent=2, ensure_ascii=False))
    elif cmd == "repos":
        for name in ordered_repos(lv):
            meta = lv["releasable_repos"][name]
            print("\t".join([
                name,
                os.path.join(SERVICES_ROOT, name),
                ",".join(meta["version_files"]),
                meta["changelog"],
                meta["version_group"],
            ]))
    elif cmd == "wtroot":
        print(os.path.join(SERVICES_ROOT, lv["worktree_root"]))


if __name__ == "__main__":
    main()
