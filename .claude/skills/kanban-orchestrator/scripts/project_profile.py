"""Perfil por proyecto (`project-profile.json`): esquema, lectura, validación y config efectiva.

Solo biblioteca estándar, sin red. El archivo vive en la raíz del repo (override: env `KANBAN_PROFILE`).
Sin archivo, o con perfil vacío, la config no cambia. Nunca se copian secretos al perfil ni desde él.
"""
import copy
import json
import os

PROFILE_FILE = "project-profile.json"
ENV_VAR = "KANBAN_PROFILE"
SCHEMA_VERSION = 1
STAGE_KEYS = ("backlog", "sprint", "en_desarrollo", "por_probar", "pruebas_erroneas",
              "pruebas_ok", "liberado", "archivado")
CONNECTORS = ("admin", "files")
VERSION_MODES = ("unified", "per_repo")

_ENV_KEYS = ("server", "deploy_command")
_ENV_EXTRA_KEYS = ("ssh", "deployable_repos", "checks")
_SSH_KEYS = ("host", "user", "ssh_key", "remote_path")


class ProfileError(Exception):
    """El perfil no se puede leer (JSON inválido o ilegible)."""


def _default_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", "..", ".."))


def profile_path(root=None):
    override = os.environ.get(ENV_VAR)
    if override:
        return override
    return os.path.join(root or _default_root(), PROFILE_FILE)


def load_profile(root=None):
    """Devuelve el perfil como dict, o `None` si el archivo no existe. `ProfileError` si es inválido."""
    path = profile_path(root)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise ProfileError(f"{path}: no se pudo leer el perfil ({e})") from e
    if not isinstance(data, dict):
        raise ProfileError(f"{path}: el perfil debe ser un objeto JSON")
    return data


def _check_keys(obj, allowed, path, errors):
    for k in obj:
        if k not in allowed:
            errors.append(f"{path + '.' if path else ''}{k}: clave desconocida")


def _obj(parent, key, path, errors):
    """Devuelve el sub-objeto si existe y es dict; registra error si es de otro tipo."""
    if key not in parent:
        return None
    v = parent[key]
    p = f"{path}.{key}" if path else key
    if not isinstance(v, dict):
        errors.append(f"{p}: debe ser un objeto")
        return None
    return v


def _str(v, path, errors, allow_empty=False):
    if not isinstance(v, str) or (not allow_empty and not v.strip()):
        errors.append(f"{path}: debe ser una cadena{'' if allow_empty else ' no vacía'}")
        return False
    return True


def _validate_env_extras(env, p, errors):
    """Valida `ssh`, `deployable_repos` y `checks` de un entorno."""
    ssh = _obj(env, "ssh", p, errors)
    if ssh is not None:
        _check_keys(ssh, _SSH_KEYS, f"{p}.ssh", errors)
        for k in _SSH_KEYS:
            if k not in ssh:
                errors.append(f"{p}.ssh.{k}: obligatorio")
            else:
                _str(ssh[k], f"{p}.ssh.{k}", errors)
    repos = _obj(env, "deployable_repos", p, errors)
    if repos is not None:
        rp = f"{p}.deployable_repos"
        if not repos:
            errors.append(f"{rp}: debe tener al menos un repo")
        for name, cfg in repos.items():
            if not isinstance(cfg, dict):
                errors.append(f"{rp}.{name}: debe ser un objeto")
                continue
            _check_keys(cfg, ("server_dir", "runtime_source"), f"{rp}.{name}", errors)
            if "server_dir" not in cfg:
                errors.append(f"{rp}.{name}.server_dir: obligatorio")
            else:
                _str(cfg["server_dir"], f"{rp}.{name}.server_dir", errors)
            if "runtime_source" in cfg and not isinstance(cfg["runtime_source"], bool):
                errors.append(f"{rp}.{name}.runtime_source: debe ser booleano")
    if "checks" in env:
        checks = env["checks"]
        if not isinstance(checks, list):
            errors.append(f"{p}.checks: debe ser una lista de cadenas")
        else:
            for i, c in enumerate(checks):
                _str(c, f"{p}.checks[{i}]", errors)


def validate_profile(data):
    """Lista de errores `"<ruta.del.campo>: <motivo>"`; vacía si el perfil es válido."""
    errors = []
    if not isinstance(data, dict):
        return [": el perfil debe ser un objeto"]
    top = ("schema_version", "project", "board", "stages", "branches", "environments", "release", "stack", "extra")
    _check_keys(data, top, "", errors)

    if data.get("schema_version") != SCHEMA_VERSION or isinstance(data.get("schema_version"), bool):
        errors.append(f"schema_version: obligatorio y debe ser {SCHEMA_VERSION}")

    project = data.get("project")
    if not isinstance(project, dict):
        errors.append("project.key: obligatorio (project debe ser un objeto con key)")
    else:
        _check_keys(project, ("key", "name"), "project", errors)
        if "key" not in project:
            errors.append("project.key: obligatorio")
        else:
            _str(project["key"], "project.key", errors)
        if "name" in project:
            _str(project["name"], "project.name", errors)

    board = _obj(data, "board", "", errors)
    if board is not None:
        _check_keys(board, ("connector", "files", "admin"), "board", errors)
        if "connector" in board and board["connector"] not in CONNECTORS:
            errors.append(f"board.connector: valor no permitido (válidos: {', '.join(CONNECTORS)})")
        files = _obj(board, "files", "board", errors)
        if files is not None:
            _check_keys(files, ("dir",), "board.files", errors)
            if "dir" in files:
                _str(files["dir"], "board.files.dir", errors)
        admin = _obj(board, "admin", "board", errors)
        if admin is not None:
            _check_keys(admin, ("board_id", "columns", "tags"), "board.admin", errors)
            if "board_id" in admin and (isinstance(admin["board_id"], bool)
                                        or not isinstance(admin["board_id"], (int, str))):
                errors.append("board.admin.board_id: debe ser entero o cadena")
            for k in ("columns", "tags"):
                if k in admin and not isinstance(admin[k], dict):
                    errors.append(f"board.admin.{k}: debe ser un objeto")

    stages = _obj(data, "stages", "", errors)
    if stages is not None:
        _check_keys(stages, ("used", "names"), "stages", errors)
        if "used" in stages:
            used = stages["used"]
            if not isinstance(used, list):
                errors.append("stages.used: debe ser una lista")
            else:
                for i, k in enumerate(used):
                    if k not in STAGE_KEYS:
                        errors.append(f"stages.used[{i}]: columna desconocida {k!r} (válidas: {', '.join(STAGE_KEYS)})")
        names = _obj(stages, "names", "stages", errors)
        if names is not None:
            for k, v in names.items():
                if k not in STAGE_KEYS:
                    errors.append(f"stages.names.{k}: columna desconocida (válidas: {', '.join(STAGE_KEYS)})")
                else:
                    _str(v, f"stages.names.{k}", errors)

    branches = _obj(data, "branches", "", errors)
    if branches is not None:
        _check_keys(branches, ("main", "integration"), "branches", errors)
        for k in ("main", "integration"):
            if k in branches:
                _str(branches[k], f"branches.{k}", errors)

    envs = _obj(data, "environments", "", errors)
    if envs is not None:
        _check_keys(envs, ("test", "production"), "environments", errors)
        for name in ("test", "production"):
            if name not in envs or envs[name] is None:
                continue
            env = envs[name]
            p = f"environments.{name}"
            if not isinstance(env, dict):
                errors.append(f"{p}: debe ser un objeto o null")
                continue
            _check_keys(env, _ENV_KEYS + _ENV_EXTRA_KEYS, p, errors)
            for k in _ENV_KEYS:
                if k in env:
                    _str(env[k], f"{p}.{k}", errors)
            _validate_env_extras(env, p, errors)

    release = _obj(data, "release", "", errors)
    if release is not None:
        _check_keys(release, ("delete_merged_branches", "version_mode", "tag_prefix"), "release", errors)
        if "delete_merged_branches" in release and not isinstance(release["delete_merged_branches"], bool):
            errors.append("release.delete_merged_branches: debe ser booleano")
        if "version_mode" in release and release["version_mode"] not in VERSION_MODES:
            errors.append(f"release.version_mode: valor no permitido (válidos: {', '.join(VERSION_MODES)})")
        if "tag_prefix" in release:
            _str(release["tag_prefix"], "release.tag_prefix", errors, allow_empty=True)

    stack = _obj(data, "stack", "", errors)
    if stack is not None:
        _check_keys(stack, ("test_command", "naming", "docs", "rules"), "stack", errors)
        for k in ("test_command", "naming", "docs"):
            if k in stack:
                _str(stack[k], f"stack.{k}", errors)
        if "rules" in stack:
            rules = stack["rules"]
            if not isinstance(rules, list):
                errors.append("stack.rules: debe ser una lista de cadenas")
            else:
                for i, r in enumerate(rules):
                    _str(r, f"stack.rules[{i}]", errors)
    return errors


def effective_config(cfg, profile):
    """Copia profunda de `cfg` con el perfil encima. Sin perfil o sin campo declarado no cambia nada."""
    out = copy.deepcopy(cfg) if cfg is not None else {}
    if not profile:
        return out
    board = profile.get("board") or {}
    if "connector" in board:
        out["board_connector"] = board["connector"]
    files = board.get("files") or {}
    if "dir" in files:
        out.setdefault("board_files", {})
        out["board_files"] = dict(out["board_files"] or {}, dir=files["dir"])
    admin = board.get("admin") or {}
    for src, dst in (("board_id", "board_id"), ("columns", "columns"), ("tags", "tags")):
        if src in admin:
            out[dst] = copy.deepcopy(admin[src])
    branches = profile.get("branches") or {}
    release = profile.get("release") or {}
    lv_changes = {}
    if "main" in branches:
        lv_changes["main_branch"] = branches["main"]
    if "integration" in branches:
        lv_changes["develop_branch"] = branches["integration"]
    if "tag_prefix" in release:
        lv_changes["tag_prefix"] = release["tag_prefix"]
    if lv_changes:
        out["liberar_version"] = dict(out.get("liberar_version") or {}, **lv_changes)
    return out
