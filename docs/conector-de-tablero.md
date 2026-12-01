# Conector de tablero

El orquestador no habla con un tablero concreto: pide cada operación a un **conector** que cumple un
contrato fijo. Existen tres conectores: `admin` (la API del admin de Kreanet, el comportamiento de
siempre, usado por Enpiso), `files` (tablero en archivos del repo, ver `docs/conector-archivos.md`) y
`factory` (el tablero de Factory vía su back, ver `docs/conector-factory.md`).

## Contrato

Vive en `.claude/skills/kanban-orchestrator/scripts/board_connector.py`:

- `OPERATIONS`: diccionario nombre -> resumen. Sus claves son exactamente los subcomandos de `kanban_api.py`.
- `BoardConnector`: clase base. `run(operation, args)` despacha a un método `_op_<nombre con _>(args)`
  (guiones pasan a guion bajo); si no existe lanza `NotImplementedError`. `operations()` lista lo soportado.
- `ConnectorError`: error del conector (config inválida, módulo ausente).
- `get_connector(cfg)`: lee la clave `board_connector` de la config (opcional; por omisión `admin`) e
  importa el módulo del conector.

Los argumentos y la salida de cada operación son los del subcomando homónimo de `kanban_api.py`
(ver `.claude/skills/kanban-orchestrator/references/helpers-api.md`); el conector no cambia ese formato.

## Operaciones por grupo

| Grupo | Operaciones |
|---|---|
| Lectura | `config`, `board`, `tags`, `cards`, `card`, `card-comments`, `requirement`, `attachments`, `attach-download`, `board-processes`, `card-times` |
| Movimiento | `move`, `archive`, `unarchive`, `assign` |
| Comentarios | `comment-card`, `comment-req` |
| Etiquetas | `tag-add`, `tag-remove` |
| Adjuntos | `attach`, `attach-delete` |
| Checklist | `checklist`, `checklist-item`, `item-update` |
| Creación | `create-card` |

La lista autoritativa es `OPERATIONS` en el código.

## Conector admin

`board_connector_admin.py` define `AdminConnector(cfg=None)`. Su `run` delega en
`kanban_api.COMMANDS[operation]` (import perezoso), es decir, el código de siempre: autenticación Bearer,
endpoints del admin y verificación posterior de escrituras. Una operación desconocida lanza
`NotImplementedError`.

## Quién pasa por el conector

- `kanban_api.py` (CLI): `main()` hace `get_connector(cfg).run(cmd, args)`. Lo usan `run_queue.py`,
  `gen_tasks.py` y `task_status.py` invocando el CLI, sin cambios.
- `build_queue.py`: pide `cards` y `card` al conector (la descripción exige una llamada por tarjeta).
- Excepción vigente de la frontera: `.claude/skills/release-version/scripts/kanban_release.py` aún habla
  con la API del admin directo (`admin_api`/`urllib.request` propio). Un conector distinto de `admin` no
  cubre aún la liberación.

La prueba `tasks/_scripts/tests/test_connector_boundary.py` vigila que `build_queue.py` no importe
`kanban_api` y documenta la excepción anterior.

## Configuración

```json
{ "board_connector": "admin" }
```

La clave es opcional; sin ella se usa `admin`. No está en `config.example.json`. Valores: `admin`,
`files` (con `board_files.dir`; `docs/conector-archivos.md`) o `factory` (con `board_factory`;
`docs/conector-factory.md`).

## Agregar otro conector

El conector `files` es el ejemplo de referencia de uno sin red (`docs/conector-archivos.md`).

1. Crear `board_connector_<nombre>.py` junto a `board_connector.py` con una clase que herede de
   `BoardConnector` e implemente un método `_op_<operacion>` por cada operación soportada.
2. Registrarlo en `get_connector` (importar el módulo y devolver su clase para `<nombre>`).
3. Poner `"board_connector": "<nombre>"` en `config.local.json`.
4. Mantener argumentos y salida de cada operación idénticos al subcomando de `kanban_api.py`.
5. Probar contra el contrato con `tasks/_scripts/tests/test_connector_contract.py` (usa un módulo falso)
   y `test_connector_admin.py`; el estado del ciclo se controla con `test_baseline_*.py`.
