# Flujo — Sprint: bloqueos, paralelismo, pruebas y seguimiento de errores

> Tareas manuales y tag `bloqueo`, desarrollo en paralelo, validación dirigida de pruebas y seguimiento de los tags `error` y `auditoria` en En Desarrollo.

### Tareas manuales y tarjetas bloqueadas (tag `bloqueo`)

Un plan puede generar tareas con `Executor type` distinto de `claude` (`human` — ej. tocar
configuración fuera de este workspace —, `copilot`/`codex`/`other`). Estas nunca las ejecuta
el agente y nunca cuentan para el gate de "todas las tareas terminan" (ver paso de ejecución
del Sprint arriba). Dos casos:

- **Independiente** (ninguna tarea `claude` depende de ella): no bloquea nada. El sprint
  cierra normal (push + borra worktree, documento de QA) con esa tarea documentada como
  pendiente — en el comentario de cierre de la tarjeta, nombrándola por su título, nunca
  solo por `TASK-N`.
- **Bloqueante** (alguna tarea `claude` tiene `Depends on` esa tarea manual, directa o
  transitivamente, y sigue sin terminar): el agente no puede completar esa tarea `claude`
  todavía. Al llegar al punto en que ninguna tarea `claude` restante puede avanzar más
  (todas las que faltan están bloqueadas por manuales sin terminar):
  1. Pushea lo que sí completó (`finish_worktree.sh` por cada repo con avance) y borra el
     worktree — nada queda sin respaldar. **No** corre la validación dirigida final ni
     genera el documento de QA todavía (el sprint no está realmente terminado).
  2. Pone el tag **`bloqueo`** a la tarjeta (queda en "En Desarrollo").
  3. Comenta en la tarjeta, en lenguaje simple y nombrando las tareas por su título: qué
     tarea manual falta, quién debería hacerla, y qué tarea del agente queda esperándola.
  4. **En cada barrido siguiente**, revisar las tarjetas gestionadas en "En Desarrollo" con
     tag `bloqueo` (de este barrido o de anteriores): si el `KanbanChecklistItem` de la
     tarea manual bloqueante ya quedó marcado como hecho por el humano (`is_done: true` /
     `percent: 100` en el board), reflejarlo también en el `.md` de esa tarea
     (`Status: DONE`, `Completed at`) y **reabrir el worktree** de cada repo con tareas
     pendientes (`create_worktree.sh`, `status=reopened`) para terminar las tareas `claude`
     que estaban esperando. Si el humano todavía no la marcó, no tocar la tarjeta este
     barrido — el tag se queda.
  5. Cuando **todas** las tareas `claude` de la tarjeta (las de antes + las recién
     retomadas) llegan a `READY FOR REVIEW`, seguir el cierre normal del sprint (validación
     dirigida, doc del sistema, documento de QA, `finish_worktree.sh` de los repos
     reabiertos, plan a `plan/completed/`) y **quitar el tag `bloqueo`**.

  Si aparece un nuevo bloqueo más adelante (ej. al corregir un hilo de error aparece otra
  dependencia manual sin terminar), el tag se vuelve a poner — el mecanismo es el mismo
  cada vez.

### Desarrollo en paralelo (varias tarjetas en Sprint en el mismo barrido)

Como cada tarjeta corre en su propio worktree por repo, el aislamiento ya está resuelto — lo
único que falta para aprovecharlo es que el barrido efectivamente lance el trabajo en paralelo
en vez de recorrer las tarjetas una por una en el hilo principal. Por eso, al detectar cuántas
tarjetas gestionadas hay en Sprint este barrido:

- **0** → nada que hacer en esta columna.
- **1** → ejecutar el procedimiento de esta sección directamente en el hilo principal; lanzar
  un subagente para una sola tarjeta no aporta nada.
- **2 o más** (hasta `sprint_execution.max_parallel_cards`, config, valor sugerido inicial: 3;
  si hay más tarjetas gestionadas en Sprint que el límite, tomar las más antiguas por posición
  en la columna y dejar el resto anotado en el reporte final del barrido para procesarlas en
  el siguiente) → **es obligatorio** lanzar un subagente dedicado por tarjeta (uno por cada
  una, en paralelo) que ejecute el procedimiento completo de esta sección para su tarjeta en
  solitario, nunca recorrerlas en serie en el hilo principal. El hilo principal espera a que
  todos los subagentes terminen antes de seguir con las columnas siguientes del barrido (o,
  si el usuario pidió explícitamente no bloquear, deja los subagentes corriendo y recoge sus
  resultados en el reporte de un barrido posterior). Cada subagente es dueño exclusivo del
  worktree de su tarjeta; ninguno toca el de otra tarjeta ni el checkout compartido.

**Corridas de pruebas en paralelo**: toda corrida de pruebas (dirigida o completa) pasa por
`.claude/skills/kanban-orchestrator/scripts/suite_runner.py` (DEC-005), que toma un
**candado global** antes de correr — nunca hay dos suites a la vez, de ningún repo (el
incidente que motivó esto: 2026-10-08, una corrida colgada 7h frenó el desarrollo de
DIS-01-43 sin que nadie lo notara). Los subagentes no coordinan turnos a mano: indicar en
el prompt de cada uno que **solo** corra pruebas con `suite_runner.py` — nunca
`npm test`/`npx jest`/`npx vitest` directos, que saltarían el candado y el chequeo de
salud del entorno (Postgres arriba, memoria disponible). El resto del trabajo de esas dos
tarjetas (escribir código, commits, y el push+borrado final de cada una) sí avanza en
paralelo sin restricción — no dependen entre sí porque ninguna toca el checkout compartido.

### Validación dirigida de pruebas (antes del documento de QA — DEC-005)

**La suite completa ya no corre por tarjeta.** Corre una sola vez, antes de publicar: en
`/deploy-test` (Fase 2c) y en el camino automático de "Por Probar" (ver esa sección más
abajo). Aquí, por cada repo afectado por el plan, se corren **solo las pruebas
relacionadas con lo que cambió la tarjeta**, dentro de su worktree:

```
python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py run <repo> \
    --worktree <ruta-del-worktree> --mode targeted --base origin/main
```

- **Qué selecciona**: `jest --changedSince=origin/main` (back/app) o
  `vitest run --changed origin/main` (front) — los tests nuevos/cambiados y los que
  importan (directa o transitivamente) un archivo que la rama cambió. `web` no tiene
  suite automatizada — si un plan la toca, su validación sigue siendo manual (`npm run
  build` + revisión visual).
- El runner toma el **candado global** (nunca dos suites a la vez), chequea Postgres y
  memoria antes de correr y tiene tiempo máximo por repo (config `test_suite`).
  `status=env_error` o `timeout` **no es un pass**: dejar un comentario simple en la
  tarjeta ("validación de pruebas pendiente por entorno: <motivo>") y seguir con el
  cierre — sin reintentar en bucle.
- `num_total_tests: 0` con un plan que pedía pruebas nuevas = faltan pruebas: es un
  criterio de aceptación incumplido de la tarea, no un "pass".

Por cada prueba fallida (se asume de la tarjeta: solo corrieron pruebas relacionadas con
su cambio):
- **Corregir** y re-correr primero solo las fallidas (`--only @<json del run>`), y al
  final la dirigida completa otra vez. Máximo **3 intentos por fallo**; si los agota →
  comentario raíz `### ERROR-SPRINT #<n>` (`<n>` contador local a la tarjeta, empezando
  en 1) con prompt autosuficiente (repo, archivo, comando exacto para reproducir, salida
  del error, hipótesis) + tag **`error`**. No detiene el flujo: igual se genera y adjunta
  el documento de QA.
- **Si hay motivo concreto para creer que no lo causó la tarjeta**, comprobarlo:
  `suite_runner.py run <repo> --ref origin/main --mode full --only @<json del run>`. Si
  también falla en `main` → no es de la tarjeta: **no** crear hilo ni tag `error`; dejar
  un comentario en la tarjeta de mantenimiento (`test_suite.maintenance.card_id`) con
  repo, test, mensaje y la tarjeta que lo encontró — se corrige en la rama de
  mantenimiento durante el próximo `/deploy-test`.

**Retirado por DEC-005**: los hilos `### ERROR-PREEXISTENTE` nuevos y
`PREEXISTING_FAILURES.md` como registro activo (queda como histórico de solo lectura —
ver "Archivos clave"). Los hilos `### ERROR-PREEXISTENTE` que ya existan en tarjetas
viejas se procesan igual con el mecanismo `Corregir`/`Corregido` de "Seguimiento de
tarjetas con tag `error`", pero la corrección va a la **rama de mantenimiento**
(`test_suite.maintenance.branch`, creada desde `origin/main` si no existe en ese repo; si
existe, `git merge origin/main` primero), no a la rama de la tarjeta — y se deja
constancia en la tarjeta de mantenimiento, nunca se actualiza más
`PREEXISTING_FAILURES.md`.

**[MANUAL — desarrollador, en "En Desarrollo"]** pruebas locales + correcciones/mejoras con
la IA. Cuando está bien, **el desarrollador mueve la tarjeta a "Por Probar"**. El agente NO.

### Seguimiento de tarjetas con tag `error` en "En Desarrollo"

En cada barrido, además de lo anterior, el agente revisa las tarjetas gestionadas que estén
en **En Desarrollo** y tengan el tag **`error`** (no solo las que él mismo movió en este
barrido — también las de barridos anteriores). Por cada una:

1. Leer todos los comentarios de la tarjeta (`card-comments`) y agrupar en hilos: cada
   comentario raíz cuyo `message` empiece con `### ERROR-SPRINT #<n>` o
   `### ERROR-PREEXISTENTE #<n>` es la cabeza de un hilo de error; sus respuestas son los
   comentarios con ese `parent_comment_id`.
2. Para cada hilo de error que **no** tenga ya una respuesta del propio agente con
   `Corregido` o `No Corregido` como última respuesta (ver punto 3), mirar la **última
   respuesta del hilo por fecha** (`created_at`), sin importar quién la escribió:
   - Si esa última respuesta es exactamente la palabra **`Corregir`** (sin distinguir
     mayúsculas/minúsculas ni espacios extra) → el humano autorizó la corrección de ese
     error específico. Proceder al punto 3.
   - Cualquier otro contenido (incluida la ausencia total de respuestas) → no actuar sobre
     ese hilo en este barrido; seguir esperando.
3. Al corregir un hilo autorizado, **si es un `### ERROR-PREEXISTENTE` heredado de antes de
   DEC-005**, la corrección va a la **rama de mantenimiento** (`test_suite.maintenance.branch`
   de ese repo, no a la rama de la tarjeta — ver "Validación dirigida de pruebas"). Para
   `### ERROR-SPRINT` el worktree original de la tarjeta ya no existe (se borró al cerrar el
   sprint — ver paso "Sprint"). **Dónde hacer la corrección**: revisar primero el checkout
   compartido del repo (`git rev-parse --abbrev-ref HEAD` + `git status --porcelain`):
   - **Si ya está en `feature/<ID-DEL-PLAN>-<slug>` y está limpio** (sin cambios sin
     commitear) → es el caso esperado, porque normalmente el desarrollador está revisando
     justo esa tarjeta cuando autoriza la corrección con `Corregir`. Corregir directamente
     ahí, verificar con `suite_runner.py run <repo> --worktree <checkout> --mode targeted`
     + `--only` de la prueba del hilo, commitear y **pushear de inmediato** — sin worktree.
   - **Si no** (otra rama, o la misma rama pero con cambios sin commitear del desarrollador)
     → nunca tocar el checkout compartido (podría estar probando otra tarjeta, o con
     ediciones propias a medias). En su lugar, reabrir un worktree temporal sobre la rama ya
     existente (`create_worktree.sh`, modo "reopen" — nunca vuelve a crearla con `-b`,
     perdería el historial ya pusheado), corregir ahí, verificar igual con `suite_runner.py`,
     pushear, y borrar ese worktree de nuevo al terminar.

   Cuando termina:
   - Si quedó **completamente corregido y verificado** → responder en el hilo (mismo
     `parent_comment_id` que el comentario raíz del error) con la palabra **`Corregido`**.
   - Si **no se pudo corregir** → responder en el hilo con **`No Corregido`** seguido de la
     explicación de por qué no se pudo (causa real, qué se intentó, qué se necesitaría).
4. Al final del barrido, para cada tarjeta con tag `error`: si **todos** sus hilos de error
   quedaron con `Corregido` como última respuesta (no quedó ningún hilo pendiente ni ningún
   `No Corregido`), **quitar el tag `error`** de la tarjeta. Si queda al menos un hilo sin
   `Corregir` autorizado, o con `No Corregido`, el tag se mantiene.

### Seguimiento de tarjetas con tag `auditoria` en "En Desarrollo"

Igual que con el tag `error`, pero para los hallazgos sin resolver de la auditoría de
entrega (Gate 2, ver arriba). En cada barrido, el agente revisa las tarjetas gestionadas en
**En Desarrollo** con tag **`auditoria`** (de este barrido o de anteriores) — mismo
mecanismo de hilo que "Seguimiento de tarjetas con tag `error`":

1. Agrupar comentarios en hilos: cada raíz `### AUDITORIA-PENDIENTE #<n>` es la cabeza de un
   hilo de auditoría; sus respuestas son los comentarios con ese `parent_comment_id`.
2. Por cada hilo sin `Corregido`/`No Corregido` del agente como última respuesta: si la
   última respuesta del hilo es exactamente la palabra `Corregir`, el humano autorizó la
   corrección — proceder. Cualquier otro contenido (o ninguna respuesta): no tocar ese hilo
   este barrido.
3. Al corregir un hilo autorizado, mismo criterio de dónde trabajar que en los hilos de
   `error`: checkout compartido si ya está en la rama de la tarjeta y limpio; si no,
   worktree temporal reabierto sobre la rama existente (`create_worktree.sh`, modo
   "reopen"). Corregir código/pruebas, volver a correr la suite/prueba relevante del repo,
   pushear, y responder en el hilo `Corregido` (si quedó verificado) o `No Corregido` +
   explicación (si no se pudo).
4. Al final del barrido, si **todos** los hilos de auditoría de la tarjeta quedaron
   `Corregido`, **quitar el tag `auditoria`**. Si queda al menos uno sin `Corregir`
   autorizado o en `No Corregido`, el tag se mantiene. Una tarjeta puede tener a la vez tag
   `error` y tag `auditoria` (arrastrando los dos tipos de pendiente) — se procesan de forma
   independiente, cada uno con su propio conjunto de hilos.
