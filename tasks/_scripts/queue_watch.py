#!/usr/bin/env python3
"""Visor en vivo de una cola de run_queue.py (solo lectura; no toca la cola ni su proceso).

Uso: python3 tasks/_scripts/queue_watch.py REQ [--every 5] [--lines 12] [--once]
Muestra el estado de la cola, cada tarjeta (estado, intentos, duración) y lo último que hace la sesión activa
(textos del asistente y herramientas, tomados de tasks/_logs/<COLA>/<clave>.log). Salir: Ctrl-C.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

TB = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ICON = {"queued": "·", "running": "▶", "done": "✔", "failed": "✘", "blocked": "⊘"}


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def tail_events(path, wanted, max_bytes=400_000):
    """Últimos `wanted` eventos legibles (texto del asistente o herramienta) del log JSON-por-línea."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in raw:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") != "assistant":
            continue
        for part in (ev.get("message") or {}).get("content") or []:
            if part.get("type") == "text" and part.get("text", "").strip():
                out.append("  " + " ".join(part["text"].split())[:150])
            elif part.get("type") == "tool_use":
                inp = part.get("input") or {}
                hint = inp.get("description") or inp.get("file_path") or inp.get("command") or inp.get("subagent_type") or ""
                out.append(f"    ⚙ {part.get('name')}: {' '.join(str(hint).split())[:110]}")
    return out[-wanted:]


def render(name, lines):
    status = load(os.path.join(TB, "tasks", "_queues", f"{name}.status.json"))
    if not status:
        return f"No hay {name}.status.json: la cola no ha arrancado o el nombre es otro."
    out = [f"Cola {status.get('queue')}  estado: {status.get('state')}  latido: {status.get('heartbeat')}  "
           f"(ahora {datetime.now().strftime('%H:%M:%S')})", ""]
    active = None
    for c in status.get("cards", []):
        secs = c.get("seconds")
        dur = f"{int(secs) // 60} min" if isinstance(secs, (int, float)) else ""
        started = c.get("started") or ""
        after = f"  espera: {', '.join(c['after'])}" if c.get("status") == "queued" and c.get("after") else ""
        out.append(f" {ICON.get(c.get('status'), '?')} {c['key']:<10} {c.get('status'):<8} intentos {c.get('attempts')} "
                   f"{dur:<7} {started} {c.get('result') or ''}{after}")
        if c.get("status") == "running":
            active = c["key"]
    for a in status.get("attention") or []:
        out.append(f" ! {a.get('kind')}: {a.get('card')} {a.get('msg')}")
    if active:
        log = os.path.join(TB, "tasks", "_logs", name, f"{active}.log")
        mtime = os.path.getmtime(log) if os.path.exists(log) else None
        ago = f"{int(time.time() - mtime)} s" if mtime else "sin log"
        out += ["", f"Sesión activa {active} — último movimiento hace {ago}:"] + (tail_events(log, lines) or ["  (sin eventos legibles aún)"])
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("queue")
    ap.add_argument("--every", type=int, default=5)
    ap.add_argument("--lines", type=int, default=12)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    try:
        while True:
            text = render(a.queue, a.lines)
            if a.once:
                print(text)
                return
            sys.stdout.write("\033[2J\033[H" + text + "\n\n(Ctrl-C para salir; la cola sigue corriendo)\n")
            sys.stdout.flush()
            time.sleep(a.every)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
