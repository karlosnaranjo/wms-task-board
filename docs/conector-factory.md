# Conector factory

`board_connector_factory.py` (`FactoryConnector`) implementa el contrato del conector de tablero sobre el
**tablero de Factory** (módulo Board del back, `projects/:projectId/board/...`). El cliente HTTP vive en
`board_factory.py` (`BoardFactoryClient`). Contrato general: `docs/conector-de-tablero.md`.

## Configuración

```json
{
  "board_connector": "factory",
  "board_factory": {
    "base_url": "https://factory.ejemplo.com/api",
    "project_id": "<uuid del proyecto>",
    "email_env": "FACTORY_BOARD_EMAIL",
    "password_env": "FACTORY_BOARD_PASSWORD",
    "dir": "board-factory"
  }
}
```

- `base_url` incluye el prefijo global del back. `project_id` es el proyecto cuyo tablero se usa.
- `email_env` y `password_env` son **nombres de variables de entorno**: el secreto nunca va en un archivo.
- `dir` (opcional, por omisión `board-factory`, relativo a la raíz del repo; acepta ruta absoluta) guarda el
  estado local; está en `.gitignore`.
- `KANBAN_CONFIG` apunta a otra config para probar un ciclo sin tocar `config.local.json`.
- Sin `admin_api.token`: con este conector `kanban_api.load_config` no lo exige.

## Usuario de servicio

Crear en Factory un usuario dedicado, **sin 2FA** (el login automatizado no puede resolver el segundo
factor; si el back responde `twoFactorRequired`/`twoFactorSetupRequired` el conector falla con un error
claro), con rol que tenga `board.listar` y los permisos de escritura del tablero. Exportar sus credenciales en
las variables nombradas arriba. El token se renueva solo (un reintento ante 401).

## Mapeo de ids

El contrato usa enteros; el back usa UUID. Mapeo estable:

- Columna: su `position` (1-based). Las claves de `columns` de la config siguen mapeando nombres a ids.
- Etiqueta: índice 1-based por nombre ordenado sin mayúsculas.
- Tarjeta: su `number` (respaldo: UUID). El back expone `GET .../cards/by-number/:number`.
- Checklists e ítems: ids locales globales (máximo de todos los sidecars + 1).

## Qué vive dónde

En el tablero de Factory: tarjetas (crear en backlog, mover, etiquetas, descripción), comentarios y
respuestas a errores, adjuntos (subir, bajar, borrar). Se envían tal cual; `priority_id`/`assignee_ids` de
`create-card` se ignoran con un aviso.

En archivos locales (`<dir>/<number>.local.json`, el back no tiene ese concepto): asignados, archivado,
checklists e ítems (`assign`, `archive`, `unarchive`, `checklist`, `checklist-item`, `item-update`).
`cards` oculta las archivadas y `card` muestra `archived_at: "local"`. `move` no toca el sidecar.

## Límites

- Estado local por máquina: no se comparte entre desarrolladores ni se ve en la web.
- `attach-download`/`attach-delete` sin tarjeta recorren las tarjetas (más lento).
- Con `attach` el título solo aparece en la salida; el back guarda el nombre del archivo.
- `comment-card` con padre solo acepta un error raíz.
- `gen_tasks.py` y `task_status.py` funcionan sin cambios (solo usan `checklist`, `checklist-item`,
  `item-update`, locales).

Pruebas: `tasks/_scripts/tests/test_connector_factory_{read,write,local,cycle}.py` (servidor falso, sin red).
