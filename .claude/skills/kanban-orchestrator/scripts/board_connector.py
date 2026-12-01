"""Contrato del conector de tablero: operaciones que el motor pide al tablero y clase base de todo conector.

Sin red ni lectura de config al importar. El conector se elige con la clave opcional `board_connector`
de la config (ausente = `admin`, el comportamiento de siempre).
"""
import importlib

DEFAULT_CONNECTOR = "admin"

OPERATIONS = {
    # lectura
    "config": "Configuración del tablero y ids resueltos",
    "board": "Columnas del tablero",
    "tags": "Etiquetas del tablero",
    "cards": "Barrido de tarjetas gestionadas",
    "card": "Detalle de una tarjeta",
    "card-comments": "Comentarios de una tarjeta",
    "requirement": "Detalle de un requerimiento",
    "attachments": "Adjuntos de una tarjeta",
    "attach-download": "Descarga un adjunto",
    "board-processes": "Procesos del tablero",
    "card-times": "Tiempos de una tarjeta",
    # movimiento
    "move": "Mueve una tarjeta de columna",
    "archive": "Archiva una tarjeta",
    "unarchive": "Desarchiva una tarjeta",
    "assign": "Asigna una tarjeta",
    # comentario
    "comment-card": "Comenta una tarjeta",
    "comment-req": "Comenta un requerimiento",
    # etiquetas
    "tag-add": "Agrega una etiqueta",
    "tag-remove": "Quita una etiqueta",
    # adjuntos
    "attach": "Adjunta un archivo",
    "attach-delete": "Elimina un adjunto",
    # checklist
    "checklist": "Crea o lee el checklist",
    "checklist-item": "Agrega un ítem al checklist",
    "item-update": "Actualiza un ítem del checklist (key=value)",
    # creación
    "create-card": "Crea una tarjeta",
}


class ConnectorError(Exception):
    """Error de un conector (configuración inválida, operación fallida)."""


class BoardConnector:
    """Clase base: un conector implementa `_op_<nombre con _>` por cada operación que soporta."""

    name = "base"

    def operations(self):
        return sorted(op for op in OPERATIONS if hasattr(self, self._method(op)))

    @staticmethod
    def _method(operation):
        return "_op_" + operation.replace("-", "_")

    def run(self, operation, args):
        if operation not in OPERATIONS:
            raise NotImplementedError(f"operación desconocida: {operation}")
        handler = getattr(self, self._method(operation), None)
        if handler is None:
            raise NotImplementedError(f"el conector '{self.name}' no soporta la operación: {operation}")
        return handler(args)


def get_connector(cfg):
    name = (cfg or {}).get("board_connector", DEFAULT_CONNECTOR)
    if name == "admin":
        module = importlib.import_module("board_connector_admin")
        return module.AdminConnector(cfg)
    if name == "files":
        module = importlib.import_module("board_connector_files")
        return module.FilesConnector(cfg)
    if name == "factory":
        module = importlib.import_module("board_connector_factory")
        return module.FactoryConnector(cfg)
    raise ConnectorError(f"board_connector desconocido: {name!r} (válidos: admin, files, factory)")
