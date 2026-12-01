"""Varias cuentas de Claude para run_queue.py: lista de cuentas, elección por tarjeta y marcado de agotadas.

Lógica pura (sin lanzar nada). Seguridad: aquí solo se maneja el NOMBRE de la variable de entorno del token
(`token_env`); el valor nunca se lee ni se devuelve, salvo en `child_env` de run_queue.py, en el entorno del hijo.
Solo stdlib.
"""
import json
import os

QUOTA_DEFAULT_WAIT = 20 * 60        # igual que queue_guard: si no se sabe cuándo se reinicia la cuota
QUOTA_MAX_WAIT = 6 * 3600
DEFAULT_PAUSE_AT = 0.9


def validate_accounts(data):
    """Errores (lista de textos; vacía = válida) de una lista de cuentas ya cargada."""
    if not isinstance(data, list) or not data:
        return ["la lista de cuentas debe ser un arreglo JSON no vacío"]
    errs, seen = [], set()
    for i, a in enumerate(data):
        where = f"cuenta #{i + 1}"
        if not isinstance(a, dict):
            errs.append(f"{where}: debe ser un objeto")
            continue
        key = a.get("key")
        if not isinstance(key, str) or not key.strip():
            errs.append(f"{where}: falta `key` (texto no vacío)")
        else:
            where = f"cuenta '{key}'"
            if key in seen:
                errs.append(f"{where}: clave repetida")
            seen.add(key)
        cd = a.get("config_dir")
        if not isinstance(cd, str) or not cd.strip():
            errs.append(f"{where}: falta `config_dir`")
        elif not os.path.isdir(os.path.expanduser(cd)):
            errs.append(f"{where}: `config_dir` no existe ({cd})")
        te = a.get("token_env")
        if te is not None and (not isinstance(te, str) or not te.strip()):
            errs.append(f"{where}: `token_env` debe ser el nombre de una variable de entorno (texto) o faltar")
        if "active" in a and not isinstance(a["active"], bool):
            errs.append(f"{where}: `active` debe ser true o false")
        if "position" in a and (isinstance(a["position"], bool) or not isinstance(a["position"], (int, float))):
            errs.append(f"{where}: `position` debe ser un número")
    return errs


def normalize_accounts(data):
    """Cuentas con `config_dir` expandido, `active` (por omisión true) y `position` (por omisión, su lugar en la lista)."""
    out = []
    for i, a in enumerate(data):
        out.append({"key": a["key"], "config_dir": os.path.expanduser(a["config_dir"]),
                    "token_env": a.get("token_env") or None, "active": a.get("active", True),
                    "position": a.get("position", i)})
    return out


def load_accounts(path):
    """Lee y valida el archivo de cuentas. Devuelve (cuentas, errores); con errores, las cuentas son [].

    Los errores nunca incluyen valores de tokens (el archivo solo trae nombres de variables)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError as e:
        return [], [f"no pude leer {path}: {e.strerror or e}"]
    except ValueError as e:
        return [], [f"{path} no es JSON válido: {e}"]
    errs = validate_accounts(data)
    return ([] if errs else normalize_accounts(data)), errs


def has_token(account, environ):
    """True si la cuenta no usa token o su variable `token_env` existe y no está vacía (sin exponer el valor)."""
    te = account.get("token_env")
    return not te or bool((environ or {}).get(te))


def missing_token_vars(accounts, environ):
    """Nombres de variable (nunca valores) de las cuentas activas cuyo `token_env` no está definido."""
    return [a["token_env"] for a in accounts if a.get("active", True) and not has_token(a, environ)]


def ordered(accounts, account_order=None):
    """Cuentas activas por `position`; las claves de `account_order` (orden de control) van primero, en ese orden."""
    active = sorted((a for a in accounts if a.get("active", True)), key=lambda a: a.get("position", 0))
    if not account_order:
        return active
    rank = {k: i for i, k in enumerate(account_order)}
    return sorted(active, key=lambda a: rank.get(a["key"], len(rank)))   # sort estable: el resto conserva su position


def is_apt(usage, pause_at, now):
    """¿La cuenta admite una sesión nueva? `usage` desconocido (None o vacío) = apta."""
    usage = usage or {}
    resets = usage.get("resets_at")
    if resets is not None and resets <= now:
        return True                                  # la ventana ya se reinició: la lectura guardada está vencida
    five = usage.get("five_hour")
    if five is not None and five >= pause_at:
        return False
    if resets is not None and resets > now and usage.get("status") not in (None, "allowed") \
            and not str(usage.get("status")).startswith("allowed"):
        return False
    return True


def pick_account(accounts, usage_by_account, pause_at, now, account_order=None, environ=None):
    """La primera cuenta apta (activa, por `position` o `account_order`) o None.

    Apta: `five_hour` por debajo de `pause_at` y sin `resets_at` futuro con estado distinto de `allowed`. Si se pasa
    `environ`, además su `token_env` debe existir ahí."""
    for a in ordered(accounts, account_order):
        if environ is not None and not has_token(a, environ):
            continue
        if is_apt((usage_by_account or {}).get(a["key"]), pause_at, now):
            return a
    return None


def mark_exhausted(usage_by_account, key, resets_at, now):
    """Marca la cuenta como agotada hasta `resets_at` (o `QUOTA_DEFAULT_WAIT` si no hay o ya pasó). Devuelve el epoch."""
    until = resets_at if resets_at and resets_at > now else now + QUOTA_DEFAULT_WAIT
    prev = usage_by_account.get(key) or {}
    usage_by_account[key] = {"five_hour": max(1.0, prev.get("five_hour") or 0), "seven_day": prev.get("seven_day"),
                             "resets_at": until, "status": "rejected"}
    return until


def wait_seconds(accounts, usage_by_account, now, account_order=None, environ=None):
    """Segundos hasta que alguna cuenta vuelva a estar apta: el `resets_at` más próximo (con 60 s de margen).

    Sin ningún `resets_at` futuro conocido, `QUOTA_DEFAULT_WAIT`. Tope `QUOTA_MAX_WAIT`."""
    futures = [u["resets_at"] for a in ordered(accounts, account_order)
               if (environ is None or has_token(a, environ))
               for u in [(usage_by_account or {}).get(a["key"]) or {}]
               if u.get("resets_at") and u["resets_at"] > now]
    if not futures:
        return QUOTA_DEFAULT_WAIT
    return min(QUOTA_MAX_WAIT, int(min(futures) - now) + 60)
