"""Entrada del agente: `python3 -m agent --config <ruta>`.

Orden: configuración -> candado de instancia única -> chequeos de arranque (incluye matar huérfanos: solo tras
tener el candado, para no tocar los procesos de otro agente vivo) -> registro de las colas -> `Worker.run_forever`.
Códigos de salida: 0 parada ordenada, 2 configuración inválida, 3 ya hay otro agente con el mismo candado.
"""
import argparse
import fcntl
import logging
import os
import signal
import sys
import threading

from . import queues, startup
from .api import ApiClient
from .config import ConfigError, load_config
from .logsafe import Redactor, install_redaction
from .worker import Worker

log = logging.getLogger("agent")

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_LOCKED = 3
LOCK_NAME = "agent.lock"


class AlreadyRunning(Exception):
    """Otro agente tiene el archivo de candado."""


class InstanceLock:
    """`flock` exclusivo no bloqueante sobre `<state_dir>/agent.lock`; se mantiene mientras viva el objeto abierto."""

    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, LOCK_NAME)
        self._fd = None

    def acquire(self):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise AlreadyRunning(self.path) from None
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        self._fd = fd
        return self

    def release(self):
        if self._fd is not None:
            try:
                os.close(self._fd)  # cerrar libera el flock
            finally:
                self._fd = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


def _setup_logging(redactor):
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    install_redaction(handler, redactor)
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return handler


def _install_signals(stop_event):
    def on_signal(signum, _frame):
        log.info("señal %s recibida: parada ordenada", signal.Signals(signum).name)
        stop_event.set()

    return {sig: signal.signal(sig, on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}


def main(argv=None, env=None, stop_event=None, api=None, setup_logging=False, install_signals=None, ssh_dir=None,
         limit_mode=None, handlers=None, worker_kwargs=None, orphan_term_wait=startup.ORPHAN_TERM_WAIT):
    """Arranca el agente y devuelve el código de salida. Pensada para invocarse también desde un hilo en las pruebas.

    `api`: cliente ya construido (pruebas); `install_signals`: None = solo si es el hilo principal;
    `handlers`: None = el `HANDLERS` global (se registran las colas en él); `worker_kwargs`: intervalos del `Worker`.
    """
    parser = argparse.ArgumentParser(prog="agent", description="Agente de Trabajo de Factory")
    parser.add_argument("--config", help="ruta de agent.json (por omisión FACTORY_AGENT_CONFIG o agent/agent.json)")
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    stop_event = stop_event or threading.Event()

    try:
        config = load_config(args.config, env)
    except ConfigError as exc:  # el mensaje nombra el campo, nunca el valor
        print(f"agent: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    redactor = Redactor([config.token])
    if setup_logging:
        _setup_logging(redactor)

    lock = InstanceLock(config.state_dir)
    try:
        lock.acquire()
    except AlreadyRunning:
        print(f"agent: ya hay otro agente en ejecución (candado {lock.path})", file=sys.stderr)
        return EXIT_LOCKED
    except OSError as exc:
        print(f"agent: no se pudo abrir el candado en {config.state_dir}: {type(exc).__name__}", file=sys.stderr)
        return EXIT_CONFIG

    previous = {}
    try:
        use_signals = install_signals if install_signals is not None else \
            threading.current_thread() is threading.main_thread()
        if use_signals:
            previous = _install_signals(stop_event)

        report = startup.run_startup_checks(config, ssh_dir=ssh_dir, limit_mode=limit_mode,
                                            orphan_term_wait=orphan_term_wait)
        mode = report["limit_mode"][0] if report.get("limit_mode") else limit_mode

        if handlers is None:
            queues.register()
        else:
            queues.register(handlers)
        api = api or ApiClient(config.factory_url, config.token, redactor=redactor)
        worker = Worker(config, api, redactor, handlers=handlers, limit_mode=mode, **(worker_kwargs or {}))
        log.info("agente iniciado (%d workspaces, hasta %d trabajos a la vez)", len(config.workspaces),
                 config.max_concurrent)
        if not stop_event.is_set():
            worker.run_forever(stop_event)
        log.info("agente detenido")
        return EXIT_OK
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        lock.release()


if __name__ == "__main__":
    sys.exit(main(setup_logging=True))
