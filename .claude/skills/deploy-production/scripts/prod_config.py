#!/usr/bin/env python3
"""Helper de configuración para el despliegue a producción.

Fuente única: environments.production del perfil del proyecto. Solo stdlib. Sin perfil, o con
`production` ausente o null, `status` imprime `skipped` y los demás subcomandos salen con exit 3.
Códigos: 1 configuración inválida, 2 perfil ilegible o uso incorrecto, 3 omitido.
DEPLOY_CONFIG_ROOT (opcional) reemplaza la raíz del repo (pruebas).

Subcomandos:
  status → `configured` o `skipped` (exit 0)
  config → JSON {server, deployable_repos, checks}
  repos  → nombre<TAB>ruta_local<TAB>server_dir
  checks → una línea por comando de environments.production.checks
  server → host, user, ssh_key (expandido), remote_path, uno por línea
"""
import json
import os
import sys

# (.../task-board/.claude/skills/deploy-production/scripts/prod_config.py)
REPO_ROOT = os.path.abspath(os.environ.get("DEPLOY_CONFIG_ROOT") or
                            os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
SERVICES_ROOT = os.path.dirname(REPO_ROOT)

SKIPPED = "Sin servidor de producción configurado en el perfil: despliegue a producción omitido."
SAME_SERVER = "el servidor de producción debe ser distinto al de pruebas"


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _is_placeholder(value):
    v = str(value).strip()
    return (not v) or v.startswith("PEGAR") or "REEMPLAZAR" in v.upper()


def _load_environments():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "..", "kanban-orchestrator", "scripts"))
    import project_profile
    try:
        profile = project_profile.load_profile(REPO_ROOT)
    except project_profile.ProfileError as e:
        die(f"Perfil ilegible: {e}", 2)
    envs = (profile or {}).get("environments")
    return envs if isinstance(envs, dict) else {}


def resolve():
    """Devuelve (estado, config); estado 'configured' o 'skipped'. Valida o sale con exit 1."""
    envs = _load_environments()
    prod = envs.get("production")
    if prod is None:
        return "skipped", None
    p = "environments.production"
    if not isinstance(prod, dict):
        die(f"{p} debe ser un objeto o null")
    ssh = prod.get("ssh")
    if not isinstance(ssh, dict) or not ssh:
        die(f"falta {p}.ssh")
    for k in ("host", "user", "ssh_key", "remote_path"):
        if not ssh.get(k):
            die(f"{p}.ssh.{k} falta")
        if _is_placeholder(ssh[k]):
            die(f"{p}.ssh.{k} sigue con valor de reemplazo")
    repos = prod.get("deployable_repos")
    if not isinstance(repos, dict) or not repos:
        die(f"{p}.deployable_repos falta o está vacío")
    for name, meta in repos.items():
        if not isinstance(meta, dict) or not meta.get("server_dir") or _is_placeholder(meta["server_dir"]):
            die(f"{p}.deployable_repos.{name}.server_dir falta o es de reemplazo")
        path = os.path.join(SERVICES_ROOT, name)
        if not os.path.isdir(os.path.join(path, ".git")):
            die(f"El repo desplegable {name} no existe como repo git en {path}.")
    test = envs.get("test")
    tssh = test.get("ssh") if isinstance(test, dict) else None
    if isinstance(tssh, dict) and tssh.get("host") == ssh["host"] \
            and tssh.get("remote_path") == ssh["remote_path"]:
        die(f"{SAME_SERVER}.")
    checks = prod.get("checks")
    return "configured", {"server": ssh, "deployable_repos": repos,
                          "checks": list(checks) if isinstance(checks, list) else []}


def main():
    cmds = ("status", "config", "repos", "checks", "server")
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        die("Uso: prod_config.py status|config|repos|checks|server", 2)
    cmd = sys.argv[1]
    state, cfg = resolve()
    if state == "skipped":
        if cmd == "status":
            print("skipped")
            return
        print(SKIPPED, file=sys.stderr)
        sys.exit(3)
    if cmd == "status":
        print("configured")
    elif cmd == "config":
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
    elif cmd == "repos":
        for name, meta in cfg["deployable_repos"].items():
            print(f"{name}\t{os.path.join(SERVICES_ROOT, name)}\t{meta['server_dir']}")
    elif cmd == "checks":
        for c in cfg["checks"]:
            print(c)
    elif cmd == "server":
        srv = cfg["server"]
        print(srv["host"])
        print(srv["user"])
        print(os.path.expanduser(srv["ssh_key"]))
        print(srv["remote_path"])


if __name__ == "__main__":
    main()
