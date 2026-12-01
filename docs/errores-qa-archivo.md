# Errores de QA en archivo

Los defectos que QA reporta de una tarjeta pueden vivir en un archivo versionable en vez de (o además de)
los comentarios del tablero. Módulo: `.claude/skills/kanban-orchestrator/scripts/qa_errors.py`; CLI:
`kanban_api.py qa-errors`.

## Ubicación y formato

Un archivo por tarjeta: `qa/<carpeta>/errores.md`, con la raíz en la del repo. `<carpeta>` es un nombre
simple (sin `/`, `\` ni `..`); cualquier otro valor se rechaza. Cada error es un bloque:

```
### ERROR-QA #1
Estado: abierto
Fuente: manual
Descripción: El botón Guardar no responde
Evidencia: captura-12.png
```

- El número es consecutivo por archivo (máximo existente + 1).
- `Estado`: `abierto`, `corregido` o `verificado` (constante `STATUSES`).
- `Fuente`: de dónde salió (`manual` por omisión, `QA Consultor (fila N)` al importar del Excel).
- `Evidencia`: `—` si no hay. La escritura es atómica (archivo temporal + reemplazo).

## Subcomandos

Todos imprimen JSON; un error de uso o de datos sale con código 2.

```bash
python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py qa-errors list <carpeta> [--card <id>]
python3 .../kanban_api.py qa-errors add <carpeta> "<descripción>" [--evidence X] [--source X] [--card <id>]
python3 .../kanban_api.py qa-errors set-status <carpeta> <n> corregido
python3 .../kanban_api.py qa-errors import-xlsx <carpeta> <archivo.xlsx>
```

## Lectura con respaldo a comentarios

`list` devuelve `{"origin": "file"|"comments"|"none", "errors": [...]}`:

- Si existe `qa/<carpeta>/errores.md`, **el archivo manda** (`origin: file`) y no se miran los comentarios.
- Si no existe y se pasó `--card`, se leen los comentarios de la tarjeta y se interpretan los hilos raíz
  `### ERROR-QA #n` (`origin: comments`); un hilo cuya última respuesta es "Corregido" cuenta como
  `corregido`; la fuente sale de la línea `Fuente:` (vacía si no hay) y la evidencia es `—`.
- Sin archivo ni `--card`: `origin: none` y lista vacía.

## Reflejo opcional

`add ... --card <id>` además publica el error como comentario `### ERROR-QA #n` en la tarjeta. Si el
comentario falla, se avisa por stderr y el error queda igualmente en el archivo.

## Importación desde el Excel QA Consultor

`import-xlsx` lee las filas Falla/Error del Excel (vía `qa_xlsx_read_fallas.py`) y agrega un error por
fila con `Fuente: QA Consultor (fila N)`; descripción = prueba y ruta, evidencia = comentarios de la fila.
Imprime `{"added": [...], "count": n}`. Es idempotente: las filas cuya fuente ya está en el archivo se
omiten, así que se puede repetir sin duplicar.

## Trampas

- `<carpeta>` es solo el nombre de la carpeta, nunca una ruta con `/`.
- No agregar a mano filas importadas del Excel: se duplicarían al reimportar; usar `import-xlsx`.
- Un `list` sin `--card` en una carpeta sin archivo no lee comentarios: devuelve `none`.
- El archivo es la fuente cuando existe: corregir un error es `set-status ... corregido`, no comentar.
