"""«Ejecutor de colas» falso para las pruebas de agent/queues.py (NO es el `run_queue.py` real).

Imita lo observable del ejecutor real: recibe `--queue <json>` (y opcionalmente `--max-parallel`/`--accounts`), escribe
`<cola>.status.json` (esquema 1, atómico) en la carpeta de la cola y termina. Su conducta sale de la propia cola
(`queueJson`): `steps` (lista de `{status: {...}, sleep: s, gate: bool, corrupt: bool}`; `gate` espera, tras escribir el estado, a que
la prueba cree `<cola>.gate-<n>` —n = índice del paso— con tope de 10 s, en vez de dormir un tiempo fijo), `print` (líneas de salida), `echo_token`
(imprime el token de `FACTORY_ACC_1`), `linger` (segundos antes de salir), `hang` (se queda dormido, para cancelar) y
`exit` (código de salida). Deja `<cola>.probe.json` con lo que observó: argv, pid, cwd, hashes de los tokens del entorno
y el archivo de cuentas (ruta, permisos y texto).
"""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone


def write_atomic(path, text):
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def wait_gate(path, timeout=10.0):
    """Apretón de manos: espera a que la prueba cree `path` (tope de seguridad para que nunca se cuelgue)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and not os.path.exists(path):
        time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue", required=True)
    parser.add_argument("--max-parallel")
    parser.add_argument("--accounts")
    args = parser.parse_args()
    with open(args.queue, encoding="utf-8") as fh:
        cfg = json.load(fh)
    name = cfg["name"]
    qdir = os.path.dirname(os.path.abspath(args.queue))
    probe = {
        "argv": sys.argv[1:], "pid": os.getpid(), "cwd": os.getcwd(),
        "env_hashes": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in os.environ.items()
                       if k.startswith("FACTORY_ACC_")},
        "claude_env": sorted(k for k in os.environ if k.startswith("CLAUDE")),
        "accounts_file": None,
    }
    if args.accounts:
        probe["accounts_file"] = {"path": args.accounts, "mode": oct(os.stat(args.accounts).st_mode & 0o777),
                                  "text": open(args.accounts, encoding="utf-8").read()}
    write_atomic(os.path.join(qdir, f"{name}.probe.json"), json.dumps(probe))
    for line in cfg.get("print", []):
        print(line, flush=True)
    if cfg.get("echo_token"):
        print("token=" + os.environ.get("FACTORY_ACC_1", ""), flush=True)
    status_path = os.path.join(qdir, f"{name}.status.json")
    for index, step in enumerate(cfg.get("steps", [])):
        if step.get("corrupt"):
            write_atomic(status_path, "{no es json")
        else:
            status = {"schema": 1, "queue": name, "project": "factory", "pid": os.getpid(),
                      "heartbeat": datetime.now(timezone.utc).isoformat(timespec="seconds"), "state": "running",
                      "stage": "develop", "stages": [{"name": "develop", "status": "running"}], "cards": [],
                      "usage": None, "attention": []}
            status.update(step.get("status", {}))
            write_atomic(status_path, json.dumps(status))
        if step.get("gate"):
            wait_gate(os.path.join(qdir, f"{name}.gate-{index}"))
        time.sleep(step.get("sleep", 0))
    time.sleep(cfg.get("linger", 0))
    if cfg.get("hang"):
        time.sleep(120)
    sys.exit(cfg.get("exit", 0))


if __name__ == "__main__":
    main()
