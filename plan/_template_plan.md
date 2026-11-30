# <ID-DEL-PLAN> — <título corto>

<!--
NOMBRE DE ARCHIVO:
- Tarjeta de un requerimiento → <requirement_number>-<slug>.md   (ej. FIX-2026-003-cierre-turno.md)
- Tarjeta manual con tag IA   → <card.number>-<card.id>-<slug>.md (ej. MED-03-84-agenda.md; card.number se repite, card.id no)

PRINCIPIO RECTOR — CORTO Y SIN REPETIR (DEC-007):
Cada dato se escribe UNA sola vez, donde se usa. Este plan NO lleva "Contexto embebido" ni "Análisis técnico":
lo que una tarea necesita (rutas, nombres, reglas, contratos, entidades y campos, ya resumido de la tarjeta y de
sus adjuntos) va en el bloque `#### Contexto` de ESA tarea; lo que ve quien aprueba va en el Resumen. Nunca
referenciar un adjunto ("ver PDF sección X"). Tope orientativo del plan completo: ~25 KB. Cada agente lee solo
su tarea (copiada en tasks/<plan>/TASK-N-*.md) + CONTRATOS.md, no este plan: por eso el Contexto de cada tarea
debe bastarle. Tareas chicas: ~6 archivos de código, un solo dominio, sin mezclar migración con endpoints o
pantallas, ~25 llamadas. Si el plan supera el size_gate (más de 8 tareas `claude` o más de 2 repos), se parte
en tarjetas hijas (ver `.claude/skills/kanban-orchestrator/references/backlog.md`).
-->

Status: draft | analysis | approved | in_progress | qa | done
Origen: requerimiento | tarjeta-manual-IA
Requirement: <requirement_number / id>  | —
Kanban card: <card_id> (number <card.number>)
Branch: feature/<ID-DEL-PLAN>-<slug>   (misma rama en cada repo afectado)
Develop target: <develop_branch de config.local.json>
Repos afectados: <solo los que aplican — ver REPOS.md>
Carpeta de tareas: `tasks/<ID-DEL-PLAN>-<slug>/`

## Objetivo
<2-3 líneas>

## Resumen para el desarrollador (sin tecnicismos)

<!--
Es lo que realmente lee quien aprueba. Viñetas en español llano, SIN nombres de tablas/columnas/clases/
endpoints ni jerga. Una viñeta por síntoma/pantalla/columna distinto (nunca fusionar varios en una frase
genérica). Por cada una: qué pasa hoy o qué falta; qué se construye o corrige (y, si se deja fuera de
alcance, decirlo con una frase de por qué); dónde lo nota el usuario (ruta de menú/pantalla). Sin largo
fijo, pero sin repetir lo que ya dice una viñeta. Quien lee solo esto debe poder aprobar con confianza.
-->

- <viñeta>

## Puntos de impacto detectados
<!--
Por cada pieza EXISTENTE que el plan modifica: quién depende de ella hoy (graphify si está disponible; si no,
grep). **Modificar** (se vuelve tarea) o **Verificar** (no cambia código, pero entra a las pruebas y al QA).
Funcionalidad nueva sin pieza existente: dejar la nota "Funcionalidad nueva, sin punto de anclaje en el grafo".
-->
- **Modificar** — <pieza> → TASK-<n>
- **Verificar** — <pieza> → prueba en "Validaciones" y caso en QA Consultor

## Alcance / Fuera de alcance
- SÍ: ...
- NO: ...

## Decisiones por confirmar (el plan ya las resuelve con la opción marcada)
1. <decisión> (**elegida**). Alternativa: <...>.

## Sprints (fases)
Cada sprint = un `KanbanChecklist`; cada tarea = un `KanbanChecklistItem`. El detalle de cada tarea está abajo.

### Sprint 1 — <nombre>
- [ ] TASK-1 — <tarea>  (repo: <repo>)
- [ ] TASK-2 — <tarea>  (repo: <repo>)

## Criterios de aceptación
- [ ] <verificable, de toda la tarjeta>

## Validaciones requeridas (por repo)
- <repo>: `<comando de pruebas dirigidas>`

## QA
- QA técnico requerido: no (documento suspendido por defecto)
- QA no técnico (consultor) requerido: sí (<qué debe cubrir>)

## Riesgos / Plan de rollback
- <riesgo> → <mitigación / cómo revertir>

## Detalle de tareas

<!--
Una entrada por TASK; `gen_tasks.py` crea de aquí los archivos tasks/<plan>/TASK-N-*.md y los ítems del Kanban.
Modelo de toda tarea: Sonnet (ninguna tarea usa Opus, decisión del dueño 2026-10-16)
(DEC-007); todo lo demás va con Sonnet, incluidas las migraciones de esquema.
-->

### TASK-1 — <título corto>
Status: TODO
Owner: unassigned
Executor type: claude | human
Depends on: none | TASK-N
Blocks: none | TASK-N
Priority: P0 | P1 | P2
Sprint: <nombre del sprint>

#### Objetivo
<qué hace esta tarea, en 1-3 líneas>

#### Contexto
<TODO lo que el agente necesita y solo eso: rutas y archivos a tocar o imitar, nombres exactos, reglas de
negocio, contratos de tareas previas, errores y permisos. Escrito aquí una sola vez.>

#### Repos afectados
##### <repo>
Branch: feature/<ID-DEL-PLAN>-<slug>
PR target branch: <develop_branch>
Archivos permitidos: <rutas>

#### Archivos prohibidos
- <rutas/capas fuera de límite; nunca otro repo en el mismo commit>

#### Criterios de aceptación
- [ ] <verificable>

#### Validaciones requeridas
- [ ] <comando exacto, un patrón por llamada>

## Historial
- <YYYY-MM-DD> — <agente/persona> — <acción>
