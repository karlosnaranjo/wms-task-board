# Sprint: bloqueos, varias tarjetas en paralelo y Gate 2 (uso poco frecuente)

> Parte del skill `kanban-orchestrator`. Se lee solo si hay una tarea manual que bloquea, más de una tarjeta en Sprint en el mismo barrido o el Gate 2 activo. Procedimiento normal: `sprint.md`.

#### Tareas manuales y tarjetas bloqueadas (tag `bloqueo`)

Cuando el paso 3 deja tareas `claude` sin poder avanzar por depender de una tarea
no-`claude` sin terminar (ver ese paso):

1. Por cada repo donde hubo avance real (al menos una tarea `claude` llegó a
   `READY FOR REVIEW`), cerrar igual ese progreso:
   `bash .claude/skills/kanban-orchestrator/scripts/finish_worktree.sh <repo>
   <ID-DEL-PLAN>-<slug>` — pushea y borra el worktree. **No** correr la validación dirigida
   final ni generar el documento de QA todavía (el sprint no terminó de verdad).
2. `tag-add <card> <config.tags.bloqueo>`. La tarjeta se queda en "En Desarrollo".
3. `comment-card <card> "<mensaje>"`: nombrar por **título** (nunca solo `TASK-N`) la tarea
   manual que falta, quién debería hacerla, y qué tarea `claude` queda esperándola.
4. **En cada barrido siguiente**, revisar las tarjetas gestionadas en "En Desarrollo" con
   tag `bloqueo` (de este barrido o de anteriores):
   - Releer el estado del `KanbanChecklistItem` de la tarea manual bloqueante. Si sigue sin
     marcarse como hecho (`is_done: false`), no tocar la tarjeta este barrido.
   - Si ya quedó marcado como hecho por el humano: reflejarlo en el `.md` de esa tarea
     (`Status: DONE`, `Completed at`) y, por cada repo con tareas `claude` pendientes,
     reabrir su worktree:
     `bash .claude/skills/kanban-orchestrator/scripts/create_worktree.sh <repo>
     <ID-DEL-PLAN>-<slug>` (sin `<base_ref>` — la rama ya existe, reporta
     `status=reopened`). Retomar la ejecución de las tareas `claude` que estaban
     esperando, con el mismo procedimiento del paso 3 (IN PROGRESS → READY FOR REVIEW).
   - Cuando TODAS las tareas `claude` de la tarjeta (las de antes + las recién retomadas)
     llegan a `READY FOR REVIEW`: correr la validación dirigida de pruebas, actualizar
     documentación del sistema, generar el documento de QA, `finish_worktree.sh` de cada repo
     reabierto, mover el plan a `plan/completed/` (pasos 4–8 normales) y
     `tag-remove <card> <config.tags.bloqueo>`.
   - Si aparece un nuevo bloqueo más adelante (ej. al corregir un hilo de error), repetir
     este mismo mecanismo desde el punto 1.

#### Desarrollo en paralelo (varias tarjetas en Sprint en el mismo barrido)

Como cada tarjeta corre en su propio worktree por repo (paso 1), el aislamiento por sí solo no
sirve de nada si el barrido igual las recorre una por una — el fan-out real es obligatorio en
cuanto hay más de una tarjeta gestionada en Sprint:

- **0 tarjetas** → nada que hacer.
- **1 tarjeta** → correr los pasos 1-8 de esta sección directamente en este mismo hilo.
- **2 o más** (hasta `sprint_execution.max_parallel_cards`, config; si sobran, priorizar las
  más antiguas en la columna y anotar el resto en el reporte final para el próximo barrido) →
  antes de invocar los subagentes, consultar `list_prs`/`triage_prs` de graphify (ver
  "Contexto de relaciones entre código" arriba, si está disponible) para ver si dos de las
  tarjetas van a tocar la misma zona del grafo — de ser así, anotarlo en el reporte del
  barrido (no bloquea el fan-out, es solo aviso). Luego invocar la herramienta `Agent` **una
  vez por tarjeta**, todas en el mismo turno (varios bloques de uso de la herramienta en una
  sola respuesta, para que corran concurrentes, no en turnos separados). Cada invocación debe
  incluir en el prompt, de forma autosuficiente: id y título de la tarjeta, ruta del plan
  (`plan/<ID-DEL-PLAN>-<slug>.md`), repos afectados, y la instrucción de ejecutar exactamente
  los pasos 1-8 de esta sección ("Sprint") del `SKILL.md` para esa tarjeta — el subagente
  hereda el mismo procedimiento, no uno distinto. Esperar los resultados de todos antes de
  seguir con las columnas siguientes del barrido (salvo que el usuario haya pedido
  explícitamente no bloquear, en cuyo caso se recogen en el reporte de un barrido posterior).
  Nunca recorrer la lista de tarjetas en Sprint en un bucle secuencial del hilo principal
  cuando hay más de una — para eso existe el worktree dedicado por tarjeta.

**Corridas de pruebas en paralelo**: toda corrida (dirigida o completa) pasa por
`suite_runner.py` (DEC-005), que toma un **candado global** — nunca hay dos suites a la vez,
de ningún repo (ver "RISK-001" en `RISKS.md`). Los subagentes no coordinan turnos a mano:
indicar en el prompt de cada uno que **solo** corra pruebas con `suite_runner.py` (nunca
`npm test`/`npx jest`/`npx vitest` directos, que saltarían el candado y el chequeo de salud
del entorno). El resto del trabajo de ambas tarjetas, incluido el paso 5 (push + cierre del
worktree), sí avanza en paralelo sin restricción — ninguna toca el checkout compartido, así
que no hay nada más que arbitrar entre ellas ni con el desarrollador.

#### Auditoría automática de entrega (Gate 2 — apagada por defecto)

**Estado por defecto en este proyecto: APAGADA** (`sprint_audit.flags.enabled=false`). Con el
flag en `false`, saltar este apartado y seguir directo al paso 5. Lo que sigue aplica solo
cuando el usuario active el flag a propósito.

Corre **después** de que la validación dirigida de pruebas anterior pasa (o queda resuelta
dentro del límite de reintentos) y **antes** de `finish_worktree.sh` (paso 5) — el worktree de la
tarjeta debe seguir abierto, porque el auditor inspecciona el código real ahí. Si hubo
fan-out por varias tarjetas en paralelo (ver "Desarrollo en paralelo" arriba), este gate
corre dentro del subagente dedicado de cada tarjeta — invocar `Agent` desde dentro de ese
subagente es válido (única excepción a la regla "sin sub-subagentes", porque el auditor es
de solo lectura y acotado). El auditor lee especificaciones/adjuntos solo como texto (`.md` o
`context/` — ver "Lectura de adjuntos"), nunca renderizando PDFs; en intentos >1 verifica
solo los hallazgos corregidos del intento anterior, no toda la entrega.

Bucle acotado por `sprint_audit.max_attempts` (config, default `1`):

1. Invocar `Agent` con un subagente **nuevo** por intento, armando el prompt desde
   `.claude/skills/kanban-orchestrator/templates/sprint_audit_prompt.md`, rellenando:
   ruta del plan (`plan/<ID-DEL-PLAN>-<slug>.md` — Objetivo, Contexto embebido, Criterios de
   aceptación, Detalle de tareas con los criterios de cada TASK) y la(s) ruta(s) del
   worktree por repo (todavía abiertas en este punto). El auditor corre `git diff`/`git log`
   ahí mismo para ver el código y las pruebas reales — **no** vuelve a correr pruebas (ya
   corrieron en la validación dirigida anterior; el auditor es de solo lectura).
2. El auditor devuelve **APROBADO** u **OBSERVACIONES** con hallazgos etiquetados:
   - `[criterio-incumplido]` — un criterio de aceptación (del plan o de una tarea) no tiene
     código que lo implemente.
   - `[cobertura-test]` — hay código pero ninguna prueba nueva/actualizada lo ejercita (no
     basta que la suite general pase).
   - `[conflicto-funcional]` — el cambio choca con comportamiento documentado existente.
   Cada hallazgo nombra archivo/tarea concreto.
3. **APROBADO** → dejar constancia con un comentario en la tarjeta (`comment-card`, campo
   `message`): `Auditoría automática de entrega — Estado: APROBADO`, intentos usados y
   timestamp (el `QA_TECNICO` como documento está apagado por defecto — ya no hay archivo
   donde anotar esta sección). Seguir al paso 5 (push + cierre del worktree).
4. **OBSERVACIONES** → corregir código/pruebas en el mismo worktree, volver a correr la
   validación dirigida del repo afectado (mismo comando de "Validación dirigida de
   pruebas"), y repetir desde el paso 1 con un subagente nuevo.
5. Si se agotan los `max_attempts` en OBSERVACIONES: no bloquear el cierre del sprint.
   - `tag-add <card> <config.tags.auditoria>`.
   - Por cada hallazgo sin resolver, un comentario raíz (`comment-card`, campo `message`)
     cuya primera línea es `### AUDITORIA-PENDIENTE #<n>` (`<n>` contador local a la
     tarjeta, empezando en 1 — comparte la numeración de marcadores con los de error si ya
     hay alguno en la tarjeta, cada tipo de marcador se distingue por su título). Debajo del
     título: prompt autosuficiente (repo, archivo/tarea, qué falta, hipótesis si la hay),
     igual de completo que `### ERROR-SPRINT`/`### ERROR-PREEXISTENTE`.
     Ese hilo de comentarios (tag `auditoria` + `### AUDITORIA-PENDIENTE #<n>`) es el único
     registro — el `QA_TECNICO` como documento está apagado por defecto.
   - Seguir al paso 5 igual (push + cierre del worktree) — un hallazgo de auditoría sin
     resolver nunca bloquea el resto del cierre, igual que un fallo con tag `error`.

Seguimiento de los hilos `### AUDITORIA-PENDIENTE #<n>` en barridos siguientes: ver
"Seguimiento de hilos de auditoría (tarjetas con tag Auditoría en En Desarrollo)" más abajo
— mismo mecanismo que "Seguimiento de hilos de error", en paralelo y de forma independiente.
