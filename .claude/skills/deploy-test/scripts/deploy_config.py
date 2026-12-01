#!/usr/bin/env python3
"""Helper de configuración para el comando /deploy-test.

Fuente: environments.test del perfil del proyecto; si no, el bloque `deploy_pruebas` de config.local.json (raíz de este repo, task-board), lo
valida y lo entrega a los scripts bash del skill. Solo stdlib. NUNCA hardcodea hosts ni
rutas: todo viene de config.local.json (plantilla: config.example.json).

Si el bloque falta o sigue con valores de reemplazo, sale con código 1 y un mensaje claro
en stderr (nunca con traceback ni KeyError). Si el perfil declara test: null y no hay
deploy_pruebas, los subcomandos salen con exit 3 (despliegue omitido). DEPLOY_CONFIG_ROOT
(opcional) reemplaza la raíz del repo (pruebas).

Subcomandos:
  config   → vuelca el bloque deploy_pruebas validado (JSON)
  repos    → una línea por repo desplegable: nombre<TAB>ruta_local<TAB>server_dir<TAB>runtime_source
  checks   → una línea por comando de environments.test.checks del perfil (vacío si no hay)
  status   → `configured` o `skipped` (exit 0); sin configurar sale con exit 1
  server   → host, user, ssh_key (expandido), remote_path — uno por línea (para bash)
"""
import json
import os
import sys

# Raíz del repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/deploy-test/scripts/deploy_config.py)
REPO_ROOT = os.path.abspath(os.environ.get("DEPLOY_CONFIG_ROOT") or
                            os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")
# Los repos de servicio de este proyecto (back, front) son hermanos de este repo (task-board)
SERVICES_ROOT = os.path.dirname(REPO_ROOT)

SKIPPED = "Sin servidor de pruebas configurado en el perfil: despliegue a pruebas omitido."
UNCONFIGURED = (
    "deploy_pruebas sin configurar: define servidor, remote_path y deployable_repos; "
    "ver config.example.json; esto lo cubre la tarjeta FAC-13"
)


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def unconfigured(detail=None):
    die(UNCONFIGURED + (f" ({detail})" if detail else ""))


def _is_placeholder(value):
    v = str(value).strip()
    return (not v) or v.startswith("PEGAR") or "REEMPLAZAR" in v.upper()


def _validate_deploy(dp, prefix, fail):
    """Valida un bloque {server, deployable_repos}; `fail(detalle)` aborta con el mensaje de la fuente."""
    srv = dp.get("server")
    if not isinstance(srv, dict) or not srv:
        fail(f"falta {prefix}.server")
    for k in ("host", "user", "ssh_key", "remote_path"):
        if not srv.get(k):
            fail(f"{prefix}.server.{k} falta")
        if k in ("host", "remote_path") and _is_placeholder(srv[k]):
            fail(f"{prefix}.server.{k} sigue con valor de reemplazo")
    repos = dp.get("deployable_repos")
    if not isinstance(repos, dict) or not repos:
        fail(f"{prefix}.deployable_repos falta o está vacío")
    for name, meta in repos.items():
        if not isinstance(meta, dict) or not meta.get("server_dir") or _is_placeholder(meta["server_dir"]):
            fail(f"{prefix}.deployable_repos.{name}.server_dir falta o es de reemplazo")
        path = os.path.join(SERVICES_ROOT, name)
        if not os.path.isdir(os.path.join(path, ".git")):
            die(f"El repo desplegable {name} no existe como repo git en {path}.")


def _read_local_config():
    """Devuelve el dict de config.local.json, o None si no existe."""
    if not os.path.exists(CONFIG_PATH):
        return None
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        die(f"No se pudo leer {CONFIG_PATH} como JSON válido: {type(e).__name__}.")
    if not isinstance(cfg, dict):
        die(f"{CONFIG_PATH} debe ser un objeto JSON.")
    return cfg


def _load_profile_env_test():
    """Devuelve (hay_clave_test, valor) del perfil; (False, None) si no hay perfil."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "..", "kanban-orchestrator", "scripts"))
    import project_profile
    try:
        profile = project_profile.load_profile(REPO_ROOT)
    except project_profile.ProfileError as e:
        die(f"Perfil ilegible: {e}")
    envs = (profile or {}).get("environments")
    if not isinstance(envs, dict) or "test" not in envs:
        return False, None
    return True, envs["test"]


def resolve():
    """Decide la fuente. Devuelve (estado, origen, dp, checks): estado 'configured' o 'skipped'.

    Perfil con environments.test completo => 'profile'; test null sin deploy_pruebas => 'skipped';
    en cualquier otro caso la ruta legacy (config.local.json) sin cambios.
    """
    has_test, test = _load_profile_env_test()
    cfg = _read_local_config()
    legacy = isinstance(cfg, dict) and "deploy_pruebas" in cfg
    if isinstance(test, dict) and test.get("ssh") and test.get("deployable_repos"):
        dp = {"server": test["ssh"], "deployable_repos": test["deployable_repos"]}
        _validate_deploy(dp, "environments.test", lambda d: die(f"Perfil: {d}"))
        checks = test.get("checks")
        return "configured", "profile", dp, list(checks) if isinstance(checks, list) else []
    if has_test and test is None and not legacy:
        return "skipped", "profile", None, []
    return "configured", "legacy", load_config()["deploy_pruebas"], []


def load_config():
    cfg = _read_local_config()
    if cfg is None:
        unconfigured(f"no existe {CONFIG_PATH}; copia config.example.json a config.local.json")
    dp = cfg.get("deploy_pruebas")
    if not isinstance(dp, dict) or not dp:
        unconfigured("falta el bloque deploy_pruebas en config.local.json")
    _validate_deploy(dp, "deploy_pruebas", unconfigured)
    return cfg


def main():
    cmds = ("config", "repos", "server", "checks", "status")
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        die("Uso: deploy_config.py config|repos|server|checks|status", 2)
    cmd = sys.argv[1]
    state, _origin, dp, checks = resolve()
    if state == "skipped":
        if cmd == "status":
            print("skipped")
            return
        print(SKIPPED, file=sys.stderr)
        sys.exit(3)
    if cmd == "status":
        print("configured")
    elif cmd == "checks":
        for c in checks:
            print(c)
    elif cmd == "config":
        print(json.dumps(dp, indent=2, ensure_ascii=False))
    elif cmd == "repos":
        for name, meta in dp["deployable_repos"].items():
            print(f"{name}\t{os.path.join(SERVICES_ROOT, name)}\t{meta['server_dir']}\t"
                  f"{'source' if meta.get('runtime_source') else 'image'}")
    elif cmd == "server":
        srv = dp["server"]
        key = os.path.expanduser(srv["ssh_key"])
        if not os.path.exists(key):
            die(f"La clave SSH {key} no existe.")
        print(srv["host"])
        print(srv["user"])
        print(key)
        print(srv["remote_path"])


if __name__ == "__main__":
    main()
