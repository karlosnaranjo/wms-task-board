# Backlog: preguntas, Gate 1, PDF del plan y estimación (uso poco frecuente)

> Parte del skill `kanban-orchestrator`. Se lee solo si la tarjeta tiene tag `incompleto` (faltan datos y hay que preguntar) o si el usuario activó el Gate 1, el PDF del plan o la estimación de tiempos (los tres apagados por defecto en este proyecto). Procedimiento normal: `backlog.md`.

#### Hilos de pregunta (tag `incompleto`)

Cuando falta información, **nunca juntar varias preguntas en un solo comentario** — cada
pregunta va independiente, para que el usuario la responda una por una sin tener que
reescribir cada pregunta+respuesta dentro del mismo comentario del bot. El formato depende
del origen, porque el admin puede no renderizar igual los dos campos (confirmar contra el
admin real de este proyecto):

- **(B) Tarjeta manual** (tag `ia`) — `comment-card <card> "<mensaje>"` sobre el campo
  `message`. Si el admin lo renderiza como **HTML sanitizado** (mismo sanitizador que la
  descripción de tarjeta — ver "Creación de tarjetas manuales..." en `docs/flujo-entrada-y-tarjetas.md`), cada
  pregunta va en HTML. Por cada pregunta, un **comentario raíz independiente** cuya primera
  línea sea el marcador `### PREGUNTA #<n>` (`<n>` contador local a la tarjeta, empezando en
  1) y el resto del cuerpo en el formato que corresponda. Mismo mecanismo que "Seguimiento de
  hilos de error" (más abajo): el usuario responde anidado, `comment-card <card> "<respuesta>"
  <parent_comment_id>` con el id de esa raíz. Al releer en el siguiente barrido:
  `card-comments <id>`, agrupar por raíz `### PREGUNTA #<n>` y sus respuestas
  (`parent_comment_id` = id de esa raíz); un hilo cuenta como resuelto si tiene al menos una
  respuesta. Si todos los hilos de pregunta de la tarjeta quedaron respondidos, pasar a "Info
  completa"; si falta alguno, seguir esperando solo ese hilo puntual (nunca repetir una
  pregunta ya respondida).
- **(A) Requerimiento** — `comment-req <id> "<body>"` sobre el campo `body`. Si el admin lo
  muestra como texto plano, sin sanitizador de HTML: las preguntas van en texto plano (nunca
  con etiquetas HTML crudas, porque no se renderizan). Igual, **una pregunta por comentario**
  — varios comentarios separados en vez de una sola lista numerada — aunque este hilo no
  soporte `parent_comment_id` anidado. Al releer, evaluar el conjunto de `comments`
  posteriores a las preguntas del bot para decidir si entre todos cubren lo preguntado.

#### Auditoría automática de plan (Gate 1 — apagada por defecto)

**Estado por defecto en este proyecto: APAGADA** (`plan_review.flags.enabled=false`). Con el
flag en `false`, saltar este apartado por completo: el tag `analisis` ya quedó puesto al
escribir el plan. Lo que sigue aplica solo cuando el usuario active el flag a propósito
(recomendado: una vez que el flujo base ya esté probado en este proyecto).

Corre **después** de poner el tag `analisis` (el tag es checkpoint; la auditoría agrega
hallazgos, no condiciona el tag). Bucle acotado por `plan_review.max_attempts` (config,
default `1`):

1. Invocar la herramienta `Agent` con un subagente **nuevo** en cada intento — nunca
   continuar la conversación de un intento anterior, para que la auditoría sea
   independiente de quien escribió el plan. Armar el prompt desde
   `.claude/skills/kanban-orchestrator/templates/plan_audit_prompt.md`, rellenando:
   ruta del plan (`plan/<ID-DEL-PLAN>-<slug>.md`), origen (`requirement <id>` o `card <id>`),
   repos afectados y las rutas del texto de los adjuntos (`.md` de la tarjeta descargados, o
   extraídos en `context/` — ver "Lectura de adjuntos"). El auditor relee la fuente original
   por su cuenta (`kanban_api.py requirement <id>` / `card <id>` / `card-comments <id>`) —
   nunca confía solamente en la sección "Contexto embebido" del plan — pero los documentos
   adjuntos los lee SIEMPRE del texto indicado, **nunca renderizando los PDFs originales**;
   más el `CLAUDE.md` raíz del workspace, el de cada repo en "Repos afectados" y, de cada
   uno, solo los `docs/` que su tabla indica para los módulos y piezas que el plan toca.
   **En intentos >1, la auditoría es solo del delta**: verificar que cada hallazgo del
   intento anterior (listados en `## Auditoría automática` del plan) quedó bien corregido —
   no re-auditar el plan completo desde cero.
2. El auditor devuelve **APROBADO** u **OBSERVACIONES** con una lista de hallazgos, cada
   uno etiquetado:
   - `[cobertura]` — algo pedido en el requerimiento/adjuntos no quedó cubierto por el plan.
   - `[conflicto]` — el plan choca con funcionalidad o documentación existente del sistema.
   - `[desalineacion]` — una tarea no se alinea con el requerimiento, o viola alguna
     convención obligatoria de implementación o las reglas de capa del `CLAUDE.md` del repo
     afectado.
3. **APROBADO** → agregar/actualizar la sección `## Auditoría automática` del plan (ver
   `_template_plan.md`) con `Estado: APROBADO`, número de intentos usados y timestamp.
   Seguir con "Aprobación de plan (manual)" abajo.
4. **OBSERVACIONES** → editar `plan/<ID-DEL-PLAN>-<slug>.md` atendiendo cada hallazgo,
   dejar constancia en `## Auditoría automática` (hallazgo + qué se corrigió) y repetir
   desde el paso 1 con un subagente nuevo (que auditará solo ese delta).
5. Si se agotan los `max_attempts` en OBSERVACIONES: dejar `Estado: OBSERVACIONES
   PENDIENTES` con la lista sin resolver en `## Auditoría automática` (el tag `analisis` ya
   está puesto — nunca reemplaza la aprobación humana, que decide con esa información a la
   vista) y un comentario (`comment-card`/`comment-req`, según el origen) avisando en simple
   que el plan quedó con observaciones automáticas pendientes de revisar antes de aprobar.

La auditoría automática **nunca** sustituye la aprobación manual de "Aprobación de plan
(manual)" abajo — sea cual sea su veredicto, el plan sigue esperando `Status: approved` en
su `.md`.

#### PDF del plan aprobado (apagado por defecto)

**Estado por defecto en este proyecto: APAGADO** (`qa_docs.flags.attach_approved_plan_pdf=
false`). Con el flag en `false`, no generar ni adjuntar nada de esto; seguir directo con
"Estimación de tiempos de la tarjeta" abajo. Lo que sigue aplica solo si el usuario activa
el flag:
1. Generar el PDF con estilos a partir del `.md` del plan:
   `python3 .claude/skills/kanban-orchestrator/scripts/plan_to_pdf.py plan/<archivo-del-plan>.md`
   (usa `pandoc` + `weasyprint`, con la hoja de estilos en
   `.claude/skills/kanban-orchestrator/templates/plan_pdf.css`; ambas herramientas
   deben estar en PATH — si faltan, el script aborta con el comando de instalación exacto,
   no las instala por su cuenta).
2. Adjuntar el PDF resultante a la tarjeta:
   `python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py attach <card_id> plan/<archivo-del-plan>.pdf "Plan aprobado — <ID-DEL-PLAN>"`.
3. Este paso ocurriría una sola vez, en el mismo barrido en que se prepara el sprint (no se
   regenera en barridos posteriores aunque el `.md` cambie después).

#### Estimación de tiempos de la tarjeta (apagada por defecto)

**Estado por defecto en este proyecto: APAGADO** (`card_process_times.flags.enabled=false`).
Con el flag en `false`, no calcular ni escribir nada de esto: ni la sección
`## Estimación de tiempos` en el `.md` del plan, ni la llamada a `card-times`. Seguir
directo con el resto del paso 3 (crear tareas/checklists, mover BACKLOG → Sprint). Lo que
sigue aplica solo si el usuario activa el flag (requiere que el admin de este proyecto tenga
el mismo concepto de "procesos por tarjeta" que el mecanismo original):

En el mismo barrido en que se prepara el sprint (una sola vez, no se regenera en barridos
posteriores), dejar el registro de tiempos estimados del ciclo completo de la tarjeta. Los
documentos de QA todavía no existen en este punto — la estimación se deriva del plan
aprobado (número y complejidad de tareas, repos afectados, pantallas/flujos tocados), que ya
define el proceso completo. Dos pasos:

1. **Sección en el plan** (`## Estimación de tiempos`, ver `plan/_template_plan.md`): tabla
   Markdown de 2 columnas (Concepto | Horas totales) + equivalente en días. Queda como
   constancia dentro del propio `.md` del plan, ya versionado en este repo.
2. **Tiempos por proceso en la tarjeta** (**nunca** como comentario): si el admin asocia
   procesos del maestro a cada tablero, y cada tarjeta guarda horas por proceso más un
   "Tiempo adicional (%)", guardar la estimación con:
   `python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py card-times
   <card_id> DES=<h> PRU=<h> DTE=<h> QAC=<h> COR=<h> pct=15`
   El subcomando resuelve cada código contra los procesos asociados al board
   (`board-processes` los lista con su `board_process_id`) y hace **upsert**: los procesos
   del board que no se envían quedan intactos, son de registro manual/humano. `pct` es la
   holgura (campo "Tiempo adicional (%)" de la tarjeta); el total en horas y días lo calcula
   y muestra el admin solo. Si la salida trae `missing_codes`, el board no tiene asociado ese
   proceso: anotarlo en el reporte del barrido para que un humano lo asocie editando el
   tablero — no usar comentarios como fallback.

Conceptos, con su proceso en el admin y su criterio de estimación:

| Concepto | Proceso (código) | Cómo estimarlo |
|---|---|---|
| Tiempo de desarrollo (IA) | Desarrollo (`DES`) | Ejecución automática del Sprint (worktrees, tareas `claude`, validación dirigida de pruebas, Gate 2). Estimación realista de agentes, no de un humano — puede ser corta (típico 0.5–4 h) y escala con número de tareas y repos afectados. |
| Tiempo de QA técnico (desarrollador) | QA Tecnico (`PRU`) | Lo que tarda el desarrollador, con el documento de QA Consultor ya entregado, en probar todas las funcionalidades del plan, corregirlas/pulirlas y mejorar la interfaz. Escala con la cantidad de pantallas y flujos tocados. |
| Tiempo de despliegue a test | Despliegue a Test (`DTE`) | Lo que tarda el skill de despliegue a pruebas: construir/actualizar la rama de integración, mergear la(s) rama(s), sincronizar el servidor de pruebas y actualizar un entorno de pruebas. Casi fijo: ~0.5–1 h. |
| Tiempo de QA consultor | QA Consultor (`QAC`) | Lo que tarda el consultor siguiendo el documento de QA consultor: en cada paso puede probar varios escenarios distintos, y debe documentar los errores encontrados — escala con la complejidad funcional, no solo con el número de pasos. |
| Tiempo de correcciones de errores | Corrección de Errores (`COR`) | Correcciones al desarrollo tras los dos QA, proporcional al tamaño y complejidad del plan. |
| Tiempo de holgura (~15%) | `pct` (Tiempo adicional de la tarjeta) | ≈15% de la suma de los cinco conceptos anteriores (soporte, reuniones, interrupciones). |
| Tiempo total de la tarjeta | — (lo calcula el admin) | Suma de los cinco conceptos + holgura. |

Redondear cada concepto a 0.5 h. En la sección del plan, el total también en **días de 8
horas** con 1 decimal (ej. `18 h → 2.3 días`); en la tarjeta ese equivalente lo muestra el
admin automáticamente.
