"""Conector `admin`: delega cada operación en la función `cmd_*` de `kanban_api.py` (comportamiento de siempre)."""
from board_connector import BoardConnector


class AdminConnector(BoardConnector):
    name = "admin"

    def __init__(self, cfg=None):
        self.cfg = cfg

    @staticmethod
    def _api():
        import kanban_api  # perezoso: kanban_api importa board_connector, evita el ciclo
        return kanban_api

    def operations(self):
        return list(self._api().COMMANDS)

    def run(self, operation, args):
        # Se busca en COMMANDS en cada llamada (no se cachea) para respetar los parches de los tests.
        handler = self._api().COMMANDS.get(operation)
        if handler is None:
            raise NotImplementedError(f"operación desconocida: {operation}")
        return handler(self.cfg, args)
