"""Configuración del agente: `agent.json` + la clave en `FACTORY_AGENT_TOKEN`. Los errores nombran el campo, nunca el valor."""
import json
import os
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_ENV = "FACTORY_AGENT_CONFIG"
TOKEN_ENV = "FACTORY_AGENT_TOKEN"
TOKEN_PREFIX = "fag_"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "agent.json"
DEFAULT_STATE_DIR = "~/.cache/factory-agent"
RUNNER_FEATURES = ("accounts", "max-parallel", "status", "only", "stages", "size-gate", "hint")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
DEFAULT_LIMITS = {"memoryMb": 6144, "cpuPercent": 400, "tasks": 2048}
DEFAULT_HEAVY_CODES = ("deploy_to_test", "update_tenant", "qa_with_ai")


class ConfigError(Exception):
    """Configuración inválida. `field` es el nombre del campo (p. ej. `workspaces.p1.path`); el mensaje nunca lleva el token."""

    def __init__(self, field_name, reason):
        self.field = field_name
        self.reason = reason
        super().__init__(f"Configuración inválida en '{field_name}': {reason}")


@dataclass(frozen=True)
class Workspace:
    path: str
    runner_features: tuple = ()


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 6144
    cpu_percent: int = 400
    tasks: int = 2048


@dataclass(frozen=True)
class AgentConfig:
    factory_url: str
    token: str = field(repr=False)  # nunca se imprime
    poll_seconds: float = 5
    max_concurrent: int = 3
    workspaces: dict = field(default_factory=dict)  # projectId -> Workspace
    state_dir: str = ""
    limits: Limits = Limits()
    heavy_slots: int = 2
    heavy_process_codes: tuple = DEFAULT_HEAVY_CODES
    ssh_allowed_fingerprints: tuple = ()
    default_model: str = "sonnet"


def _int(value, name, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(name, f"debe ser un entero >= {minimum}")
    return value


def _str_list(value, name):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(name, "debe ser una lista de textos no vacíos")
    return tuple(value)


def _validate_url(value):
    if not isinstance(value, str) or not value:
        raise ConfigError("factoryUrl", "es obligatorio y debe ser un texto")
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme == "https" and parsed.hostname:
        return value.rstrip("/")
    if parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS:
        return value.rstrip("/")
    raise ConfigError("factoryUrl", "debe ser https (http solo para localhost)")


def _validate_workspaces(value):
    if not isinstance(value, dict) or not value:
        raise ConfigError("workspaces", "debe ser un objeto { projectId: { path } } no vacío")
    out = {}
    for project_id, ws in value.items():
        base = f"workspaces.{project_id}"
        if not isinstance(ws, dict):
            raise ConfigError(base, "debe ser un objeto { path, runnerFeatures? }")
        path = ws.get("path")
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ConfigError(f"{base}.path", "debe ser una ruta absoluta")
        if not os.path.isdir(path):
            raise ConfigError(f"{base}.path", "la carpeta no existe")
        features = ws.get("runnerFeatures", [])
        if not isinstance(features, list) or any(f not in RUNNER_FEATURES for f in features):
            raise ConfigError(f"{base}.runnerFeatures", f"debe ser una lista con valores de {list(RUNNER_FEATURES)}")
        out[str(project_id)] = Workspace(path=path, runner_features=tuple(features))
    return out


def _validate_limits(value):
    if not isinstance(value, dict):
        raise ConfigError("limits", "debe ser un objeto { memoryMb, cpuPercent, tasks }")
    merged = dict(DEFAULT_LIMITS)
    for key, val in value.items():
        if key not in DEFAULT_LIMITS:
            raise ConfigError(f"limits.{key}", "campo desconocido")
        merged[key] = _int(val, f"limits.{key}")
    return Limits(merged["memoryMb"], merged["cpuPercent"], merged["tasks"])


def read_token(env=None):
    env = os.environ if env is None else env
    token = env.get(TOKEN_ENV)
    if not token:
        raise ConfigError(TOKEN_ENV, "variable de entorno ausente")
    if not token.startswith(TOKEN_PREFIX):
        raise ConfigError(TOKEN_ENV, f"debe empezar por '{TOKEN_PREFIX}'")
    return token


def _model(value, name):
    if not isinstance(value, str) or not re.match(r"^[A-Za-z0-9._:\-]{1,64}$", value):
        raise ConfigError(name, "debe ser un texto no vacío (letras, números, . _ : -), máx. 64")
    return value


def parse_config(data, env=None):
    """Valida un diccionario ya leído y la clave del entorno; devuelve `AgentConfig`."""
    if not isinstance(data, dict):
        raise ConfigError("(raíz)", "el archivo debe contener un objeto JSON")
    if "token" in data:
        raise ConfigError("token", f"la clave solo se lee de {TOKEN_ENV}, no del archivo")
    poll = data.get("pollSeconds", 5)
    if isinstance(poll, bool) or not isinstance(poll, (int, float)) or poll <= 0:
        raise ConfigError("pollSeconds", "debe ser un número > 0")
    state_dir = data.get("stateDir", DEFAULT_STATE_DIR)
    if not isinstance(state_dir, str) or not state_dir:
        raise ConfigError("stateDir", "debe ser un texto no vacío")
    state_dir = os.path.expanduser(state_dir)
    if not os.path.isabs(state_dir):
        raise ConfigError("stateDir", "debe ser una ruta absoluta")
    return AgentConfig(
        factory_url=_validate_url(data.get("factoryUrl")),
        token=read_token(env),
        poll_seconds=poll,
        max_concurrent=_int(data.get("maxConcurrent", 3), "maxConcurrent"),
        workspaces=_validate_workspaces(data.get("workspaces")),
        state_dir=state_dir,
        limits=_validate_limits(data.get("limits", {})),
        heavy_slots=_int(data.get("heavySlots", 2), "heavySlots", 0),
        heavy_process_codes=_str_list(data.get("heavyProcessCodes", list(DEFAULT_HEAVY_CODES)), "heavyProcessCodes"),
        ssh_allowed_fingerprints=_str_list(data.get("sshAllowedFingerprints", []), "sshAllowedFingerprints"),
        default_model=_model(data.get("defaultModel", "sonnet"), "defaultModel"),
    )


def load_config(path=None, env=None):
    """Lee `agent.json` (argumento, o `FACTORY_AGENT_CONFIG`, o `agent/agent.json`) y valida. Lanza `ConfigError`."""
    env = os.environ if env is None else env
    chosen = path or env.get(CONFIG_ENV) or str(DEFAULT_CONFIG_PATH)
    try:
        with open(chosen, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        raise ConfigError("(archivo)", f"no existe {chosen}") from None
    except (OSError, ValueError) as exc:
        raise ConfigError("(archivo)", f"no se pudo leer {chosen}: {type(exc).__name__}") from None
    return parse_config(data, env)
