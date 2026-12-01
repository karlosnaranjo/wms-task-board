#!/usr/bin/env python3
"""Fuente única del modelo de los agentes del orquestador.

El nombre del modelo vive SOLO en `config.local.json` → `agent_model` (plantilla en `config.example.json`).
Todo lo demás lo lee de aquí:
  - el hook PreToolUse `require_agent_model.py` (rechaza `Agent` sin ese modelo),
  - `run_queue.py` (`claude -p --model <agent_model>` y `{agent_model}` en los PROMPT_*.md),
  - el frontmatter `model:` de `workspace/.claude/agents/*.md` (se sincroniza con `sync`; lo hace también run_queue al arrancar).
Los SKILL.md y prompts no llevan el nombre: dicen "el modelo `agent_model` de la config".

Valor válido: un alias que acepte la herramienta `Agent` (`sonnet`, `opus`, `haiku`, `fable`).

Uso:
  agent_model.py get      imprime el modelo vigente
  agent_model.py check    sale con 1 si algún agente de workspace/.claude/agents difiere de la config
  agent_model.py sync     reescribe `model:` en el frontmatter de workspace/.claude/agents/*.md
"""
import glob
import json
import os
import re
import sys

TB = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # factory/task-board
WORKSPACE = os.path.dirname(TB)                                            # raíz de factory (cwd de las sesiones)
AGENTS_DIR = os.path.join(TB, "workspace", ".claude", "agents")            # versionado aquí; factory/.claude/agents es un enlace a esta carpeta
FALLBACK = "sonnet"   # solo si ni config.local.json ni config.example.json traen la clave


def get_model():
    for name in ("config.local.json", "config.example.json"):
        try:
            with open(os.path.join(TB, name)) as f:
                value = json.load(f).get("agent_model")
        except (OSError, ValueError):
            continue
        if isinstance(value, str) and value.strip():
            return value.strip()
    return FALLBACK


_MODEL_LINE = re.compile(r"^model:[ \t]*(.*?)[ \t]*$", re.M)


def _frontmatter_bounds(text):
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    return (0, end) if end != -1 else None


def agents():
    return sorted(glob.glob(os.path.join(AGENTS_DIR, "*.md")))


def drift(model):
    """[(ruta, valor_actual)] de agentes cuyo frontmatter no declara `model`."""
    out = []
    for path in agents():
        text = open(path).read()
        b = _frontmatter_bounds(text)
        m = _MODEL_LINE.search(text[: b[1]]) if b else None
        cur = m.group(1) if m else None
        if cur != model:
            out.append((path, cur))
    return out


def sync(model):
    """Fija `model:` en el frontmatter de cada agente. Devuelve las rutas modificadas."""
    changed = []
    for path, _ in drift(model):
        text = open(path).read()
        b = _frontmatter_bounds(text)
        if not b:
            continue
        head, rest = text[: b[1]], text[b[1]:]
        if _MODEL_LINE.search(head):
            head = _MODEL_LINE.sub(f"model: {model}", head, count=1)
        else:
            head = head + f"\nmodel: {model}"
        with open(path, "w") as f:
            f.write(head + rest)
        changed.append(path)
    return changed


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "get"
    model = get_model()
    if cmd == "get":
        print(model)
    elif cmd == "check":
        bad = drift(model)
        for path, cur in bad:
            print(f"{os.path.relpath(path, TB)}: model={cur!r}, config={model!r}")
        sys.exit(1 if bad else 0)
    elif cmd == "sync":
        for path in sync(model):
            print("actualizado", os.path.relpath(path, TB))
    else:
        sys.exit(__doc__)
