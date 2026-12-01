"""Lectura de las órdenes de control de una cola (`<cola>.control.json`).

Formato del archivo:
    {"seq": 3, "command": "pause|resume|cancel", "account_order": ["k2", "k1"]}

`seq` (entero) es obligatorio; `command` y `account_order` son opcionales.
Módulo puro: solo lee, nunca escribe. El ejecutor guarda el último `seq` visto.
"""
import json

VALID_COMMANDS = ("pause", "resume", "cancel")


def read_control(path, last_seq=None):
    """Devuelve {"seq", "command", "account_order"} si hay una orden con seq > last_seq.

    Devuelve None (nunca lanza) si el archivo falta o es ilegible, el JSON está roto,
    no es un objeto, `seq` no es entero, `command` es desconocido, `account_order` no
    es una lista de textos, o `seq` no supera a `last_seq`.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    seq = data.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        return None
    if last_seq is not None and seq <= last_seq:
        return None

    command = data.get("command")
    if command is not None and command not in VALID_COMMANDS:
        return None

    account_order = data.get("account_order")
    if account_order is not None:
        if not isinstance(account_order, list) or not all(isinstance(a, str) for a in account_order):
            return None
        account_order = list(account_order)

    return {"seq": seq, "command": command, "account_order": account_order}
