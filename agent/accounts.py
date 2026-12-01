"""Cuentas de Claude del agente: elegir una o todas las que Factory entrega y armar su entorno. Solo stdlib.

Lo usan `agent/queues.py` (todas las cuentas de una cola) y los procesos tipo skill (una cuenta).

- `pick_one(api, purpose, exclude_ids=None, model=None) -> Picked`: una llamada a `api.pick_account`.
- `pick_all(api, purpose, exclude_ids=None, limit=MAX_ACCOUNTS, model=None) -> Picked`: repite con `excludeIds` hasta que Factory
  responde `account: null`; ese `reason` (y `resetsAt`) quedan en el resultado.
- `env_for(account) -> {CLAUDE_CONFIG_DIR, CLAUDE_CODE_OAUTH_TOKEN | ANTHROPIC_API_KEY}` (esta última si `authType` es `api_key`): entorno extra para UNA cuenta (no imprime nada).
- `prepare_config_dir(config_dir) -> ruta`: expande `~` y crea la carpeta de la cuenta si falta (solo dentro del HOME).

Los tokens se registran en el `Redactor` del cliente en cuanto llegan (`ApiClient.pick_account` lo hace; aquí se repite
por si se pasa otro cliente). Nunca se escribe un token en un registro ni en un mensaje.
"""
import os
from dataclasses import dataclass, field

MAX_ACCOUNTS = 50  # tope de seguridad contra un servidor que no deje de devolver cuentas

CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
API_KEY_ENV = "ANTHROPIC_API_KEY"  # cuentas con `authType == "api_key"`


@dataclass
class Picked:
    """Resultado de elegir cuentas: `accounts` (lista, en el orden en que Factory las entregó), y el `reason` y
    `resets_at` de la respuesta `account: null` que cerró la enumeración (None si se cortó por el tope)."""
    accounts: list = field(default_factory=list)
    reason: str = None
    resets_at: str = None

    @property
    def account(self):
        return self.accounts[0] if self.accounts else None


def _register_token(api, account):
    redactor = getattr(api, "redactor", None)
    if redactor is not None and isinstance(account, dict):
        redactor.add(account.get("token"))


def _pick(api, purpose, exclude_ids, model=None):
    args = (list(exclude_ids) if exclude_ids else None, purpose)
    result = api.pick_account(*args, model=model) if model else api.pick_account(*args)
    account = result.get("account") if isinstance(result, dict) else None
    if isinstance(account, dict) and account.get("id") is not None:
        _register_token(api, account)
        return account, None, None
    reason = result.get("reason") if isinstance(result, dict) else None
    resets_at = result.get("resetsAt") if isinstance(result, dict) else None
    return None, reason or "none_active", resets_at


def pick_one(api, purpose, exclude_ids=None, model=None):
    account, reason, resets_at = _pick(api, purpose, exclude_ids, model)
    if account is None:
        return Picked([], reason, resets_at)
    return Picked([account])


def pick_all(api, purpose, exclude_ids=None, limit=MAX_ACCOUNTS, model=None):
    excluded = list(exclude_ids or [])
    picked = Picked()
    while len(picked.accounts) < limit:
        account, reason, resets_at = _pick(api, purpose, excluded, model)
        if account is None:
            picked.reason, picked.resets_at = reason, resets_at
            return picked
        if account["id"] in excluded:  # el servidor ignoró la exclusión: no se cicla
            return picked
        picked.accounts.append(account)
        excluded.append(account["id"])
    return picked


def prepare_config_dir(config_dir):
    """Expande `~` y, si la carpeta queda dentro del HOME del agente y no existe, la crea (0700). Devuelve la ruta.

    Fuera del HOME (o con una ruta relativa) no crea nada. Si no se puede crear, el error lo reporta quien la use."""
    path = os.path.expanduser(str(config_dir))
    home = os.path.realpath(os.path.expanduser("~"))
    if os.path.isabs(path) and os.path.realpath(path).startswith(os.path.join(home, "")):
        try:
            os.makedirs(path, mode=0o700, exist_ok=True)
        except OSError:
            pass
    return path


def env_for(account):
    """Entorno extra para lanzar un proceso con ESTA cuenta (la carpeta de configuración y su token)."""
    env = {}
    if account.get("configDir"):
        env[CONFIG_DIR_ENV] = prepare_config_dir(account["configDir"])
    if account.get("token"):
        env[API_KEY_ENV if account.get("authType") == "api_key" else TOKEN_ENV] = str(account["token"])
    return env
