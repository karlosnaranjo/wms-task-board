# Flujo — máquina de estados: Backlog y Sprint

> Qué hace el agente con una tarjeta en Backlog (análisis, plan, aprobación) y en Sprint (worktrees, tareas, cierre, QA). Continúa en `flujo-sprint-bloqueos-y-pruebas.md`.

## Máquina de estados (qué hace el agente en cada barrido)

**1. Tarjeta entra a BACKLOG.** (A) el admin la crea al aprobar un requerimiento, o (B) un
humano la crea y le pone el tag `ia`. El agente no crea tarjetas; las consume.

**2. BACKLOG, gestionada, sin tag `incompleto` ni `analisis`:**
- Leer la necesidad según el origen (incluye adjuntos).
- **Falta info** → escribir las preguntas (una por comentario, nunca todas juntas — ver
  "Preguntar con dudas" arriba y "Hilos de pregunta" del `SKILL.md`), poner el tag
  `incompleto`, asignar según la tabla.
- **Ronda de respuesta** → en el siguiente barrido releer `comments` agrupando por hilo de
  pregunta; si **todos** los hilos quedaron respondidos, quitar `incompleto` y proceder; si
  falta alguno, dejar nuevas preguntas solo para lo pendiente (nunca repetir lo ya respondido).
- **Info completa** → **primero reanudación**: si ya existe en `plan/` (o `plan/completed/`)
  un `.md` con `Kanban card: <id>` de esta tarjeta, NO se reescribe — completo → solo poner
  tag `analisis`; a medias → completarlo desde donde quedó. Si no existe, escribir el plan
  técnico en `plan/<ID-DEL-PLAN>-<slug>.md` (`ID-DEL-PLAN` = `requirement_number`, ej.
  `FIX-2026-003`, o `CARD-<number>` si es manual) y **poner el tag `analisis` de inmediato** —
  el tag es el checkpoint: el board refleja el avance aunque el barrido se corte. Máximo
  `backlog_analysis.max_cards_per_sweep` (config) redacciones nuevas por barrido (las más
  antiguas primero; el resto queda para el siguiente barrido — reanudar/tagear no cuenta
  contra el tope). Después del tag corre la **auditoría automática de plan** (Gate 1,
  `plan_review` en config — **apagada por defecto en este proyecto**, `flags.enabled=false`,
  hasta que el usuario la active a propósito): un subagente nuevo/fresco relee la fuente
  original (requerimiento/tarjeta; los documentos adjuntos solo como texto `.md`/`context/`,
  nunca renderizando PDFs) y verifica cobertura, conflictos y alineación de tareas; acotado a
  `plan_review.max_attempts` (en intentos >1 audita solo el delta corregido). Detalle en
  "Auditoría automática de plan (Gate 1)" del `SKILL.md`. Al escribir el plan, si supera el
  `size_gate` de `sprint_budget` (config: más de `max_claude_tasks` tareas `claude` o más de
  `max_repos_touched` repos), anotar en su sección `## Estimación de tiempos` una recomendación
  explícita de dividirlo en sub-tarjetas más chicas por dominio/pantalla — nota para que el
  humano decida al aprobar, no bloquea la redacción. La auditoría **nunca reemplaza** la
  aprobación humana (ver más abajo); si quedan observaciones sin resolver, quedan documentadas
  en el plan y en un comentario para que el humano las vea antes de aprobar. El plan **espera
  aprobación manual** — NO genera tareas. Los redactores de plan (si se delegan en
  subagentes) tienen prohibido lanzar agentes hijos — evita que una sola investigación
  descontrolada consuma una cantidad desproporcionada de tokens de caché.

**3. BACKLOG con tag `analisis` (plan sin aprobar):** el agente **NO actúa**; espera aprobación
manual (el revisor marca `Status: approved` en el `.md` del plan). Ese campo en el `.md` **es
la aprobación final** — el barrido normalmente corre desatendido y no hay con quién confirmar en
una conversación, así que en cuanto lo encuentra procede directo, **sin preguntar nada** ni en
este paso ni al arrancar la ejecución en Sprint (paso siguiente). En el mismo barrido en que lo
encuentra, el agente **solo prepara el sprint, no ejecuta nada todavía**:
- **Quitar el tag `analisis`** de la tarjeta al pasarla a Sprint (el tag solo marca "plan esperando
  aprobación"; una tarjeta fuera de Backlog no debe tenerlo).
- Generar tareas: un `.md` por tarea dentro de `tasks/<ID-DEL-PLAN>-<slug>/` (subcarpeta
  obligatoria, mismo nombre que el archivo del plan sin extensión — nunca tareas sueltas
  directamente en `tasks/`) + en el Kanban **un `KanbanChecklist` por sprint (fase)** y **un
  `KanbanChecklistItem` por tarea**. El plan debe indicar la ruta de la carpeta de tareas
  para que cualquier agente la localice sin buscar por nombre.
- **Estimación de tiempos de la tarjeta — apagada por defecto** (`card_process_times.flags.
  enabled=false`): el agente **no** calcula ni escribe la sección `## Estimación de tiempos`
  en el `.md` del plan, ni guarda horas por proceso en la tarjeta (`card-times`) mientras el
  flag esté apagado. Detalle (mapeo de conceptos, procesos del board, criterios de
  estimación) queda documentado sin ejecutarse en "Estimación de tiempos de la tarjeta" del
  `SKILL.md`, listo para activarse poniendo el flag en `true` cuando el admin de este
  proyecto exponga ese concepto de procesos por tarjeta.
- Mover la tarjeta BACKLOG → **Sprint**.
- El agente **NO** crea ramas ni empieza a desarrollar ninguna tarea todavía. Las ramas se
  crean recién al arrancar la ejecución (paso 4), una vez la tarjeta ya está en Sprint — así
  no quedan ramas `feature/...` vacías si el sprint nunca llega a ejecutarse.

**4. Sprint (plan aprobado, tareas creadas, ejecución y ramas sin empezar):** en el barrido en
que el agente encuentra una tarjeta en esta columna, es la señal de que las tareas están
listas para desarrollarse. **Si hay más de una tarjeta gestionada en Sprint este barrido, el
fan-out por subagente descrito en "Desarrollo en paralelo" (abajo) es obligatorio, no
opcional** — leerlo antes de empezar a procesar esta columna. **Antes de tocar el paso 1** de
cada tarjeta, evaluar el guardrail de tiempo/costo (`sprint_budget` en config): si el plan
supera `size_gate.max_claude_tasks` tareas `claude` o `size_gate.max_repos_touched` repos, no
arrancar en background sin más — en sesión interactiva, mostrar el estimado de desarrollo (si
`card_process_times` está activo) y preguntar con `AskUserQuestion` el modo de ejecución (todo
de una vez / en lotes / pausar); en sesión desatendida (`/loop`/cron), tratarlo como "en
lotes" sin preguntar. Detalle completo del gate y del checkpoint dinámico durante la ejecución
(cada `checkpoint_every_tasks` tareas, proyectando contra `session_ceiling_hours`) en
"Guardrail de tiempo/costo de Sprint" del `SKILL.md`. Lo que sigue describe el procedimiento
para una tarjeta; ese procedimiento corre en el hilo principal solo si es la única tarjeta
en Sprint, o dentro del subagente dedicado a esa tarjeta si hubo fan-out. El agente (o el
subagente, según corresponda):
- Crea, por cada repo afectado, un **git worktree dedicado a esta tarjeta** en
  `.dev-wt/<ID-DEL-PLAN>-<slug>/<repo>` (raíz de servicios, hermano de este repo y de cada
  repo real cuando existan — config `sprint_execution.worktree_root`, mismo mecanismo que el
  `worktree_root` de los skills de liberación/build), con
  `git worktree add <ruta> -b feature/<ID-DEL-PLAN>-<slug> origin/main`
  **siempre desde `main`**, nunca desde la rama de integración ni desde otra rama intermedia.
  Antes de crear la rama debe verificar la base real con git (`merge-base`, `rev-parse`) y
  comentar en la tarjeta (campo `message`) el nombre de la rama, la ruta del worktree y el SHA
  corto de la base usada por repo. **Nunca crear ni checkear la rama en el checkout compartido**
  de ningún repo de servicio — ese checkout queda siempre libre para el desarrollador (ver
  "Reglas git" abajo). **Excepción transitoria**: si un repo real todavía no tiene rama `main`
  (ej. viene de otra convención heredada), la excepción debe quedar documentada de forma
  explícita en el plan y en el comentario de la tarjeta antes de crear la rama.
- Mueve la tarjeta **Sprint → En Desarrollo** de inmediato (antes de tocar código).
- A partir de ahí, ejecuta —sin pausar a preguntar, salvo el checkpoint dinámico del guardrail de
  tiempo/costo cada `checkpoint_every_tasks` tareas— todas las `KanbanChecklistItem` de la tarjeta
  **cuyo `Executor type` (campo del `.md` de la tarea, `tasks/_template.md`) sea `claude`**, siempre
  dentro del worktree de esta tarjeta, en el orden que respete las dependencias (`Depends on` /
  `Blocks`). **Un `Agent` nuevo por tarea** (nunca uno para varias), con el `model` de `agent_model`;
  el hilo principal solo orquesta y no lee código de producto; tope de ~30 llamadas y un commit por
  agente (si no termina, commitea, anota en `CONTRATOS.md` y sigue un agente nuevo solo con lo pendiente).
  En cada tarea:
  - Antes de lanzar el agente: renombrar el `KanbanChecklistItem` → `"<título> — IN PROGRESS"` y
    reflejarlo en el `.md` de la tarea (`Status: IN_PROGRESS`, `Started at`).
  - Al terminar: renombrar → `"<título> — READY FOR REVIEW — commit <sha7> — 100%"`
    (`percent: 100`, `is_done: true`) y reflejarlo en el `.md` (`Status: READY_FOR_REVIEW`,
    `Completed at`, criterios marcados).
  - **Tareas con `Executor type` distinto de `claude`** (`human`/`copilot`/`codex`/`other`):
    el agente **nunca las ejecuta**. Quedan `TODO`, sin tocar su `KanbanChecklistItem`.
  - **Una tarea `claude` con `Depends on: TASK-X` donde TASK-X no es `claude` y sigue sin
    terminar** (o depende, aunque sea indirectamente, de una tarea así) → el agente no
    puede empezarla todavía: la deja `TODO` y sigue con cualquier otra tarea `claude`
    independiente que sí pueda avanzar. Ver "Tareas manuales y tarjetas bloqueadas" abajo
    para qué hacer cuando esto deja el sprint sin poder cerrar del todo.
- **Cuando TODAS las tareas `claude` de la tarjeta terminan** (las de otro `Executor type`
  no cuentan para este gate — quedan documentadas como pendientes, ver abajo), antes de
  generar el documento de QA, corre la **validación dirigida de pruebas** (ver siguiente
  apartado — DEC-005: ya no la suite completa por tarjeta, solo lo relacionado con el
  cambio de esta tarjeta; la suite completa corre una sola vez, antes de publicar).
- **Auditoría automática de entrega (Gate 2, `sprint_audit` en config — apagada por defecto
  en este proyecto, `flags.enabled=false`, hasta que el usuario la active a propósito)**: con
  el flag apagado este paso se salta por completo. Cuando esté activo: solo si la validación
  dirigida pasa (o queda resuelta dentro del límite de reintentos), y **con el worktree
  todavía abierto**, un subagente independiente inspecciona el código/pruebas reales del
  worktree (`git diff`/`git log`, sin volver a correr pruebas) y verifica que cada criterio de
  aceptación del plan y de cada tarea quede implementado y cubierto por una prueba (no basta
  que "la suite pase" si no hay prueba nueva cubriendo el criterio), y que no haya conflicto
  con comportamiento documentado existente. Si hay observaciones, el agente que ejecuta el
  sprint corrige código/pruebas en el mismo worktree, vuelve a correr la validación dirigida
  del repo afectado (mismo comando que "Validación dirigida de pruebas"), y repite la
  auditoría con un subagente nuevo — acotado a `sprint_audit.max_attempts`. Si tras agotar los intentos quedan observaciones sin resolver, no se bloquea el
  cierre del sprint: se pone el tag `auditoria` a la tarjeta y un comentario raíz
  `### AUDITORIA-PENDIENTE #<n>` por hallazgo sin resolver (mismo formato autosuficiente que
  `### ERROR-SPRINT`/`### ERROR-PREEXISTENTE`, ver "Seguimiento de tarjetas con tag `error`"
  más abajo — el tag `auditoria` se sigue con el mismo mecanismo de hilo
  `Corregir`/`Corregido`/`No Corregido`, ver "Seguimiento de tarjetas con tag `auditoria`").
  Detalle completo en la sección "Auditoría automática de entrega (Gate 2)" del `SKILL.md`.
  Solo al terminar este paso (con o sin tag `auditoria`) se pushea y se cierra el worktree
  (ver más abajo).
- **QA Consultor apagado** (`qa_docs.flags.generate_qa_consultor=false`, estado actual): el cierre no redacta ni adjunta
  documento de QA; el plan pasa a `plan/completed/` con `Status: qa` y la tarjeta queda en "En Desarrollo" para la prueba
  manual del dueño. Lo que sigue describe el camino con el flag en `true`.
- Con el worktree ya cerrado, se redacta `qa/<ID-DEL-PLAN>-<slug>/QA_CONSULTOR.md` (ver
  `qa/_templates/QA_CONSULTOR.md`) y se convierte a **Excel editable de 2 hojas**
  (`qa_md_to_xlsx.py` — Hoja "Resumen": intro + diagramas Mermaid como imagen; Hoja
  "Pruebas": tabla con dropdown OK/Falla/N/A, fila-resumen de conteos, completamente
  editable) que se adjunta a la tarjeta con **título fijo `QA Consultor`** — el consultor ya
  no escribe resultados sobre un PDF de solo lectura. El `.xlsx` va en
  `qa/<ID-DEL-PLAN>-<slug>/` (mismo identificador que el plan) junto al `.md` fuente, que no
  se adjunta a la tarjeta. Si `qa_docs.flags.qa_consultor_format` está en `"pdf"` (rollback
  manual), se usa el camino anterior (`plan_to_pdf.py`). El documento **QA Técnico está
  suspendido** (`qa_docs.flags.generate_technical_doc=false` — el flujo estándar de este
  proyecto solo usa el Consultor) — no se genera ni se adjunta. El resultado de la auditoría
  de entrega (Gate 2, cuando esté activo) queda solo en el tag `auditoria` y los comentarios
  `### AUDITORIA-PENDIENTE #<n>` de la tarjeta, no en un documento aparte. La tarjeta **se
  queda en "En Desarrollo"** — el agente no la mueve más; ahí empieza el turno manual del
  desarrollador.
- **Actualización de documentación del sistema** (regla permanente, ver "Documentación de cada
  repo" arriba): antes del documento de QA, actualizar en la misma rama los `docs/` del módulo
  afectado, reescribiendo el estado actual (nunca agregando una bitácora). Si apareció un módulo
  o doc nuevo, se agrega además su fila a la tabla del `CLAUDE.md` del repo. Después, correr
  `check_docs_size.py`. Nunca cerrar un sprint que cambió comportamiento documentado sin
  reflejarlo en su doc. Aplica igual a las correcciones de hilos de error en "En Desarrollo".
- **Cierre del sprint en archivos**: con las tareas `claude` al 100% (las de otro
  `Executor type` quedan documentadas como pendientes, nunca bloquean este paso — ver
  "Tareas manuales y tarjetas bloqueadas" abajo) y el documento de QA generado y adjunto,
  mover el plan con todos sus archivos acompañantes (`.md`, `.pdf`/`.xlsx`, anexos con el
  mismo prefijo `<ID-DEL-PLAN>-<slug>`) de `plan/` a **`plan/completed/`** y poner
  `Status: qa` en el `.md`. El desarrollo terminó; lo que sigue (pruebas del equipo, merge,
  liberación) ya no necesita el plan en la carpeta activa. Así `plan/` contiene únicamente
  planes sin aprobar o aprobados con desarrollo pendiente/en curso, y el barrido no tiene
  que revisar uno a uno una lista grande para encontrar los accionables.
- **El worktree se pushea y se borra al cerrar el sprint — no antes, y no espera a que la
  tarjeta avance más**: en cuanto la validación dirigida de pruebas y la auditoría de entrega
  (Gate 2, arriba) terminan — con o sin tag `auditoria` — y antes de la generación de los
  documentos de QA, el agente pushea la rama (`git push -u origin
  feature/<ID-DEL-PLAN>-<slug>`, normal, nunca force — es una rama de un solo escritor) y
  borra el worktree de inmediato. **El checkout compartido de cada repo nunca se toca
  automáticamente en ningún paso de este flujo** — sigue siempre en la rama que el
  desarrollador dejó, sin que el barrido se la cambie. Cuando 2 o 3 tarjetas terminan su
  Sprint casi al mismo tiempo, cada una simplemente queda como una rama real y completa en
  origin, lista para probarse — sin coordinación entre ellas ni con el checkout compartido.
  El propio desarrollador decide, a su ritmo y en el orden que quiera, cuál probar primero:
  hace `git checkout feature/<ID-DEL-PLAN>-<slug>` él mismo en el checkout compartido
  (necesario para probar de verdad, si el stack de desarrollo monta los repos como
  volúmenes en vivo — el worktree aislado no sirve para eso), prueba y ajusta ahí, y cuando
  está conforme mueve la tarjeta a "Por Probar" (o corre el comando de despliegue a pruebas)
  antes de pasar a la siguiente.
