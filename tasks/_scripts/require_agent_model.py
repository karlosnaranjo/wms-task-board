#!/usr/bin/env python3
"""Hook PreToolUse sobre la herramienta `Agent`: rechaza el lanzamiento si no trae el modelo de la config.

Un subagente sin `model` hereda el de la sesión principal (si el usuario está en Opus, todo el fan-out corre en
Opus). DEC-008: ninguna tarea corre con Opus, sin excepciones (reemplaza el antiguo check-agent-model.sh, que dejaba
pasar un `model` omitido y Opus con "Opus justificado:"). El modelo vigente sale de `agent_model.py` (config → `agent_model`).
Lee el JSON del hook por stdin; para rechazar, sale con código 2 y explica por stderr (el modelo lo ve).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_model import get_model  # noqa: E402


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0                              # entrada ilegible: no bloquear por un fallo del propio hook
    if data.get("tool_name") not in ("Agent", "Task"):
        return 0
    tin = data.get("tool_input") or {}
    want = get_model()
    if tin.get("subagent_type") == "fork":
        sys.stderr.write(
            "BLOQUEADO: un fork ignora `model` y corre con el modelo de la sesión principal. "
            f"Lanza un subagente normal (subagent_type distinto de 'fork') con model: \"{want}\".")
        return 2
    if tin.get("model") != want:
        got = tin.get("model") or "(omitido, heredaría el de la sesión)"
        sys.stderr.write(
            f"BLOQUEADO: todo subagente debe lanzarse con model: \"{want}\" (definido en task-board/config.local.json "
            f"→ agent_model). Recibido: {got}. Repite la llamada a Agent incluyendo model: \"{want}\".")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
