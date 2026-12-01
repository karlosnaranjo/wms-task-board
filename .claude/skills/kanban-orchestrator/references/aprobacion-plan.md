# Aprobación de plan y preparación del Sprint

> Parte del skill `kanban-orchestrator`. Se lee solo cuando un plan de `plan/` tiene `Status: approved`. Redacción del plan: `backlog.md`. Estimación de tiempos y PDF del plan (ambos apagados): `backlog-preguntas-y-gates.md`.

### Aprobación de plan (manual)
El escaneo de aprobación revisa **solo los `.md` directamente en `plan/`** — nunca
`plan/completed/` (ahí viven los planes cuyo desarrollo ya terminó; ver "Cierre del sprint en
archivos" más abajo). `plan/` solo debe contener planes sin aprobar (`draft`/`analysis`) o
aprobados con desarrollo pendiente/en curso (`approved`/`in_progress`), así el escaneo es corto.

Cuando un plan en `plan/` tiene `Status: approved`: generar tareas, escribir la estimación de
tiempos en el `.md` del plan (ver "Estimación de tiempos de la tarjeta" abajo, solo si
`card_process_times.flags.enabled=true`) y guardarla en los procesos de la tarjeta, mover
Backlog → Sprint y **quitar el tag `analisis`** de la tarjeta (`kanban_api.py tag-remove <card> <id de config.tags.analisis>`; el tag solo significa "plan esperando aprobación" y deja de aplicar al aprobarse; si la tarjeta ya no lo tiene, seguir sin error). El PDF/documento del plan aprobado y su adjunto a la tarjeta están
**apagados por defecto** (`qa_docs.flags.attach_approved_plan_pdf=false` — ver "PDF del plan
aprobado" abajo): el `.md` del plan, ya versionado en este repo, es la constancia de lo
aprobado. **No crear ramas todavía y no ejecutar ninguna tarea en este paso** — solo
preparar. Las ramas se crean recién cuando arranca la ejecución real, en el siguiente barrido
en que la tarjeta ya está en Sprint (ver siguiente sección) — así no quedan ramas
`feature/...` vacías en los repos si el sprint nunca llega a ejecutarse o se reprioriza antes
de empezar.

**Convención de archivos de tareas**: TODAS las tareas de un plan van dentro de
`tasks/<ID-DEL-PLAN>-<slug>/` (mismo `<ID-DEL-PLAN>-<slug>` que el nombre del archivo del plan,
sin la extensión `.md`), un archivo por tarea: `tasks/<ID-DEL-PLAN>-<slug>/TASK-N-<slug-tarea>.md`.
Nunca crear tareas sueltas directamente en `tasks/` — la subcarpeta es obligatoria para que
cualquier agente pueda localizar todas las tareas de un plan sin tener que buscarlas por nombre.
Cada `KanbanChecklistItem` creado en el Kanban referencia su archivo por la ruta completa
(incluyendo la subcarpeta) en el campo `message`/descripción si el endpoint lo permite, y el
plan (`plan/<archivo-del-plan>.md`, sección "Sprints"/"Detalle de tareas") debe indicar
explícitamente la ruta de la carpeta de tareas (ej. "Tareas en: `tasks/FIX-2026-7-reporte/`").

**`Status: approved` en el `.md` es aprobación final — nunca preguntar**: el usuario aprueba
un plan editando ese campo directamente en el archivo, sea a mano o vía commit, sin necesidad
de decirlo también en una conversación con el agente — de hecho el barrido normalmente corre
desatendido (`/loop`/cron) y no hay ninguna conversación en la que confirmar. En cuanto el
escaneo encuentra `Status: approved` en un plan de `plan/`, procede directo a crear tareas y
mover Backlog → Sprint, **sin `AskUserQuestion` ni ningún otro tipo de confirmación** — ni en
este paso ni más adelante, al arrancar la ejecución en Sprint (paso siguiente). Esto aplica
igual sea la primera vez que el barrido ve ese `Status: approved` o si ya lo había visto en
un barrido anterior.

#### Guardrail de tiempo/costo de Sprint

Antes del paso 1 de abajo (antes de crear el primer worktree de la tarjeta), evaluar el
**gate de tamaño** (`sprint_budget.size_gate` en config): si el plan tiene más de
`max_claude_tasks` tareas con `Executor type: claude`, o toca más de `max_repos_touched`
repos, la tarjeta **no arranca en background sin más** — es demasiado grande para asumir
que cabe en lo que queda de la sesión sin visibilidad intermedia. Por debajo del umbral,
seguir directo con el paso 1 como siempre.

Superado el gate:
- **Modo interactivo** (invocación directa del skill en una sesión de chat con el usuario
  presente — no `/loop`/cron sin nadie esperando respuesta): mostrar el estimado `DES` ya
  calculado (si `card_process_times` está activo, sección "Estimación de tiempos" del plan) y
  preguntar con `AskUserQuestion` el modo de ejecución: **(a)** todo de una vez, **(b)** en
  lotes (avanzar hasta el próximo checkpoint y volver a preguntar con costo real), o **(c)**
  dejar la tarjeta en Sprint sin tocar código todavía. Proceder según la respuesta antes de
  tocar el paso 1.
- **Modo desatendido**: nunca preguntar. Tratar la tarjeta como si el usuario hubiera
  elegido "en lotes" — ejecutar hasta el primer checkpoint (abajo) y, al llegar ahí, aplicar
  directamente la salida de "modo desatendido" del checkpoint (cierre parcial + tag
  `bloqueo`), nunca seguir de largo sin haber medido nada.

**Checkpoint dinámico** (una vez arrancada la ejecución, dentro del paso 3): cada
`sprint_budget.checkpoint_every_tasks` tareas `claude` que lleguen a `READY FOR REVIEW`,
medir el tiempo real transcurrido desde que la tarjeta entró a "En Desarrollo" y proyectar,
al mismo ritmo, el tiempo que tomarían las tareas `claude` pendientes. Si la proyección del
total (transcurrido + pendiente) cruza `sprint_budget.session_ceiling_hours` (deja margen
dentro de la ventana de sesión para la validación dirigida de pruebas, Gate 2 y el documento
de QA — nunca es el total de la ventana):
- **Interactivo**: volver a preguntar con `AskUserQuestion` (mismas 3 opciones de arriba,
  con el dato real de esta tarjeta en vez del estimado inicial) antes de seguir con el
  siguiente lote de tareas. Lo ya completado queda comiteado en el worktree — el mecanismo de
  worktrees ya garantiza que nada se pierde al pausar aquí.
- **Desatendido**: nunca preguntar. Pushear lo terminado (`finish_worktree.sh` por cada
  repo con avance) y borrar el worktree — sin correr la validación dirigida final ni
  generar el documento de QA todavía, mismo tratamiento que un bloqueo por tarea manual (ver
  "Tareas manuales y tarjetas bloqueadas" abajo). Poner tag `bloqueo` y comentar en la
  tarjeta, en lenguaje simple: cuántas tareas quedaron `READY FOR REVIEW`, cuánto tiempo
  real tomaron, y la proyección que disparó el checkpoint — para que un humano decida en el
  siguiente barrido interactivo si sigue, la divide, o la deja así.

Si el checkpoint no se dispara (la proyección se queda por debajo del techo), seguir de
largo con las tareas `claude` restantes sin volver a preguntar hasta el próximo múltiplo de
`checkpoint_every_tasks`.

**Sugerencia de división al redactar el plan** (Backlog, antes de la aprobación): si el
plan recién escrito supera el mismo `size_gate` de arriba, anotar en su sección
`## Estimación de tiempos` una recomendación explícita de dividirlo en sub-tarjetas más
chicas por dominio/pantalla — es una nota para que el humano decida al aprobar, nunca
bloquea la redacción ni dispara un subagente adicional (Gate 1 sigue apagado por defecto).
