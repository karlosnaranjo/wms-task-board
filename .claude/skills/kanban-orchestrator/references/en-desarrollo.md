# En Desarrollo

> Procedimiento del barrido para tarjetas en En Desarrollo (seguimiento de tags `bloqueo`, `error`, `auditoria`). Parte del skill `kanban-orchestrator`: índice y preparación en `../SKILL.md`. Las menciones a otras secciones "más abajo/arriba" están en el archivo hermano de `references/` que corresponda a esa columna.

### En Desarrollo (config.columns.en_desarrollo)
Si la tarjeta llegó aquí movida por el propio agente en este mismo barrido (ver punto
anterior), ya quedó con las tareas ejecutadas y el documento de QA adjunto — no hay nada más que hacer
sobre las tareas en esta vuelta. Para TODAS las tarjetas gestionadas en esta columna (de este
barrido o de barridos anteriores) que tengan el tag **`error`**, hacer el seguimiento de
hilos de error (ver siguiente apartado); para las que tengan el tag **`auditoria`**, hacer el
seguimiento de hilos de auditoría (ver el apartado después de ese) — una tarjeta puede tener
ambos tags a la vez, se procesan de forma independiente. Si una tarjeta está aquí sin tag
`error` ni `auditoria`, **NO actuar**: es turno del desarrollador (pruebas locales; él mueve
a Por Probar).

#### Seguimiento de hilos de error (tarjetas con tag `error` en En Desarrollo)

1. `card-comments <id>` y agrupar: cada comentario raíz cuyo `message` empiece con
   `### ERROR-SPRINT #<n>` o `### ERROR-PREEXISTENTE #<n>` es la cabeza de un hilo; sus
   respuestas son los comentarios con `parent_comment_id` igual al id de esa raíz.
2. Por cada hilo sin un `Corregido`/`No Corregido` del agente como última respuesta: mirar la
   respuesta más reciente del hilo por `created_at` (de cualquier autor).
   - Si es exactamente la palabra `Corregir` (case-insensitive, ignorando espacios) → sigue al
     punto 3.
   - Cualquier otra cosa (o ninguna respuesta) → no tocar ese hilo en este barrido.
3. Intentar corregir el fallo descrito en el comentario raíz (si es un
   `### ERROR-PREEXISTENTE` heredado, la corrección va a la rama de mantenimiento — ver
   "Validación dirigida de pruebas"); verificar con `suite_runner.py run <repo> --worktree
   <ruta> --mode targeted` + `--only` de la prueba del hilo. Responder en el hilo (mismo
   `parent_comment_id`):
   - Corregido y verificado → responder `Corregido`.
   - No se pudo → responder `No Corregido` + explicación (causa real, qué se intentó, qué
     se necesitaría).
4. Al terminar de revisar la tarjeta: si TODOS sus hilos de error quedaron en `Corregido`,
   quitar el tag `error` (`tag-remove`). Si queda alguno sin `Corregir` autorizado o en
   `No Corregido`, dejar el tag puesto.

#### Seguimiento de hilos de auditoría (tarjetas con tag Auditoría en En Desarrollo)

Mismo mecanismo que "Seguimiento de hilos de error" arriba, pero para los hallazgos sin
resolver de la auditoría de entrega (Gate 2, ver arriba). Se procesa de forma independiente
del tag `error` — una tarjeta puede tener ambos a la vez.

1. `card-comments <id>` y agrupar: cada comentario raíz cuyo `message` empiece con
   `### AUDITORIA-PENDIENTE #<n>` es la cabeza de un hilo de auditoría; sus respuestas son
   los comentarios con `parent_comment_id` igual al id de esa raíz.
2. Por cada hilo sin un `Corregido`/`No Corregido` del agente como última respuesta: mirar
   la respuesta más reciente del hilo por `created_at` (de cualquier autor).
   - Si es exactamente la palabra `Corregir` (case-insensitive, ignorando espacios) → sigue
     al punto 3.
   - Cualquier otra cosa (o ninguna respuesta) → no tocar ese hilo en este barrido.
3. Al corregir un hilo autorizado, el worktree original ya no existe (se cerró al terminar
   el Gate 2). Mismo criterio de dónde trabajar que en los hilos de error: checkout
   compartido si ya está en la rama de la tarjeta y limpio (`git status --porcelain` sin
   cambios); si no, worktree temporal reabierto sobre la rama existente
   (`create_worktree.sh`, modo "reopen" — nunca `-b`). Corregir código/pruebas, volver a
   correr la prueba/suite relevante del repo para verificar, pushear (de inmediato si fue
   en el checkout compartido; con `finish_worktree.sh` si fue en worktree reabierto), y
   responder en el hilo (mismo `parent_comment_id`):
   - Corregido y verificado → responder `Corregido`.
   - No se pudo → responder `No Corregido` + explicación (causa real, qué se intentó, qué
     se necesitaría).
4. Al terminar de revisar la tarjeta: si TODOS sus hilos de auditoría quedaron en
   `Corregido`, quitar el tag `auditoria` (`tag-remove`, id de `config.tags.auditoria`).
   Si queda alguno sin `Corregir` autorizado o en `No Corregido`, dejar el tag puesto.
