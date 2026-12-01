# Conector de archivos

`board_connector_files.py` (`FilesConnector`) implementa el contrato del conector de tablero sobre archivos
del propio repo: no usa red ni token. Sirve para proyectos sin admin de Kreanet. Los helpers de formato
viven en `board_files.py`. Contrato general: `docs/conector-de-tablero.md`.

## Configuración

```json
{ "board_connector": "files", "board_files": { "dir": "board" } }
```

- `board_connector: files` activa el conector. Con él `kanban_api.load_config` no exige token del admin.
- `board_files.dir` es opcional (por omisión `board`, relativo a la raíz del repo; acepta ruta absoluta).
- `KANBAN_CONFIG` (variable de entorno, opcional) apunta a otro archivo de configuración en lugar de
  `config.local.json`; así se prueba un ciclo completo sin tocar la config real.
- Las claves `columns` y `tags` de la config siguen mapeando nombres lógicos a ids, como con `admin`.

## Estructura de `board/`

```
board/
  board.json                       # columnas, etiquetas y contadores de ids
  cards/
    <n>.md                         # la tarjeta (cabecera + descripción)
    <n>.comments.json              # comentarios (lista)
    <n>.checklists.json            # checklists con sus ítems (lista)
    <n>.attachments.json           # metadatos de adjuntos (lista)
    <n>.attachments/<aid>-<nombre> # archivos adjuntos
```

Los sidecars se crean al primer uso; si no existen se leen como lista vacía.

## `board.json`

```json
{
  "id": 1, "name": "Mi tablero",
  "columns": [
    {"id": 10, "key": "backlog", "name": "Backlog"},
    {"id": 11, "key": "sprint", "name": "Sprint"},
    {"id": 12, "key": "en_desarrollo", "name": "En desarrollo"},
    {"id": 13, "key": "por_probar", "name": "Por probar"},
    {"id": 14, "key": "pruebas_erroneas", "name": "Pruebas erróneas"},
    {"id": 15, "key": "pruebas_ok", "name": "Pruebas OK"},
    {"id": 16, "key": "liberado", "name": "Liberado"},
    {"id": 17, "key": "archivado", "name": "Archivado"}
  ],
  "tags": [{"id": 1, "name": "ia"}, {"id": 2, "name": "release"}, {"id": 3, "name": "error"}]
}
```

Los contadores `next_card_id`, `next_comment_id`, `next_attachment_id` y `next_checklist_id` se
completan solos (valen 1 si faltan) y se guardan al asignar un id. Para sembrar un tablero basta crear
`board/board.json` como arriba y la carpeta `board/cards/`; las tarjetas se crean con `create-card`.
Las columnas de `config.local.json` (`columns`) deben usar los mismos ids.

## Formato de la tarjeta (`cards/<n>.md`)

```
---
id: 1
number: C-1
title: Título
column: sprint
tags: ia, release
assignees: 5, 7
order: 0
archived: false
created_at: 2026-01-01T10:00:00
updated_at: 2026-01-01T10:00:00
---
Descripción en texto libre (todo lo que sigue a la cabecera).
```

- `column` es la `key` de la columna en `board.json` (la etapa); `tags` guarda nombres separados por coma
  y `assignees` ids numéricos.
- Los campos de la cabecera no admiten saltos de línea; las etiquetas no admiten comas.
- `archived: true` hace que `archived_at` salga igual a `updated_at`.

## Ids y operaciones

- `number` es el nombre del archivo y solo admite `[A-Za-z0-9_.-]` (nunca `.` ni `..`); `id` sale del
  contador de tarjetas. Los comandos aceptan el id o el número.
- Comentarios: `{id, message, parent_comment_id, created_at}`, con respuesta anidada por padre.
- Checklists: `{id, card_id, title, items:[{id, checklist_id, title, percent, is_done}]}`; el id de ítem
  es máximo + 1 global.
- Adjuntos: metadatos `{id, title, original_name, file_name, created_at}`; el archivo se guarda como
  `<aid>-<nombre>`.
- Salida de `move`, `archive`, `assign`, `tag-add`, `tag-remove` y `create-card`: JSON compacto de una
  línea. `tag-add`/`tag-remove` que no quedan aplicados salen con código 3.

## Operaciones no soportadas

`requirement` y `comment-req` lanzan `ConnectorError`: los requerimientos adjuntos son propios del admin.

## Trampas

- El número no puede traer rutas (`../x`, `/`): se rechaza antes de tocar el disco.
- Toda escritura es atómica (archivo temporal + `os.replace`); no escribir a mano a medias mientras corre
  una cola.
- Errores de uso (tarjeta inexistente, argumentos faltantes) son `ConnectorError`.
- Pruebas: `test_board_files.py`, `test_connector_files_write.py` y `test_files_cycle.py`.
