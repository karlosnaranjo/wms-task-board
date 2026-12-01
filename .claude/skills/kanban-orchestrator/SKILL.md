---
name: kanban-orchestrator
description: Orquesta el flujo de desarrollo dirigido por el Kanban admin de este proyecto. En cada barrido recorre el board de Desarrollo vía API, clasifica las tarjetas gestionadas (con requerimiento o tag IA) por columna+tags, y ejecuta directamente la acción que corresponda según el tablero (analizar y redactar plan, crear tareas/sprints, ejecutar el sprint, corregir defectos de Pruebas Erróneas) — sin modo dry-run por defecto. Por tarjeta corre solo las pruebas relacionadas con su cambio (la suite completa corre antes de publicar la rama de integración, DEC-005). Para tarjetas en "Por Probar" sin tag Release, pregunta una vez por el lote si corre el skill deploy-test; si se confirma, corre la suite completa sobre el candidato y, si no hay fallos nuevos de esa tarjeta, publica la rama sobre la rama de integración actual (mismo mecanismo del skill deploy-test, sin recrearla) y sincroniza el servidor de pruebas — nunca reinserta datos de prueba, eso sigue siendo manual. Úsalo cuando el usuario pida "barrer el kanban", "procesar tarjetas", "correr el orquestador" o lance /loop sobre este flujo.
---

# kanban-orchestrator

Orquestador del flujo de desarrollo de este proyecto. `CLAUDE.md` (raíz de este repo) es el índice
con las reglas permanentes; el detalle de cada columna está en `docs/flujo-*.md` (reglas) y en
`references/` de este skill (procedimiento). **Lee solo lo de la columna que vas a procesar, completo,
antes de actuar** — cargar todo de entrada es lo que dispara el consumo de tokens.


## 0. Preparación (cada invocación)

1. Cargar config: `python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py config` (lee `config.local.json`). Si falta
   el archivo o el token, **abortar** con mensaje claro — nunca usar IDs hardcodeados.
2. Validar tablero: `python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py board` → confirmar que el board y los IDs
   de columnas/tags de la config existen. Si un id no existe (el admin puede haber cambiado
   sus columnas/tags desde la última vez que se completó `config.local.json`), avisar y
   abortar.
3. **Modo de ejecución (definido 2026-10-08, decisión del dueño del producto): el barrido
   actúa directamente según lo que dice el tablero, sin un modo dry-run por defecto ni una
   confirmación genérica previa.** Por columna:
   - **Backlog**: redactar el plan (o las preguntas si falta info) y poner el tag
     correspondiente — sin preguntar.
   - **Plan con `Status: approved`**: crear tareas y mover Backlog → Sprint — sin preguntar
     (ya era así, ver "Aprobación de plan (manual)").
   - **Sprint**: ejecutar las tareas `claude` y mover a "En Desarrollo" — sin preguntar (ya
     era así).
   - **Pruebas Erróneas** con defectos reportados (hilo de comentario con respuesta
     `Corregir`, o fila Falla/Error en el Excel de QA Consultor adjunto): ejecutar la
     corrección y devolver la tarjeta a "En Desarrollo" cuando quede resuelta — sin
     preguntar (ya era así, ver esa sección).
   - **Por Probar sin tag `release`**: **preguntar** con `AskUserQuestion` si corre el skill
     `deploy-test` sobre las tarjetas listas antes de tocar nada — ver el cambio en esa
     sección más abajo (ya no se publica automáticamente sin confirmar).
   - **Las demás columnas/situaciones** (ambigüedades no cubiertas arriba, tarjetas en "En
     Desarrollo"/"Pruebas OK"/"Liberado" sin tag `error`/`auditoria`, etc.): el agente puede
     preguntar si algo no está claro, en vez de adivinar.
4. **Regla permanente de documentación del sistema**: todo cambio de comportamiento que el
   agente implemente (tareas de sprint, correcciones de hilos de error o de defectos de QA en
   "Pruebas Erróneas") deja actualizada la documentación afectada como parte del mismo trabajo.
   La forma está fijada en "Documentación de cada repo" de `CLAUDE.md`:
   - `CLAUDE.md` corto como índice;
   - el detalle en `<repo>/docs/arquitectura/` y `<repo>/docs/modulos/`, describiendo el estado
     actual, sin IDs de tarjeta, fechas ni bitácora;
   - topes de 300 y 600 líneas;
   - `check_docs_size.py` antes del commit.
   Ver también el paso "Actualización de documentación del sistema" del cierre de sprint.
5. **Auto-saneamiento de worktrees de Sprint** (solo si `sprint_execution.flags.enabled` es
   `true` — apagado por defecto en este proyecto): `bash
   .claude/skills/kanban-orchestrator/scripts/cleanup_worktrees.sh`. Con el flujo
   normal (`finish_worktree.sh` al terminar cada Sprint o corrección de error, ver esa
   sección), un worktree vive solo unos minutos/horas — si el reporte muestra alguno más
   viejo que eso, es casi siempre un barrido que se interrumpió a medias (crash, corte)
   antes de llegar al push+cierre, no uso normal. Revisar de qué tarjeta es (por el
   `<ID-DEL-PLAN>-<slug>` en la ruta) y si ya está limpio y pusheado, borrarlo con
   `remove_worktree.sh`; si tiene trabajo sin terminar, retomarlo (la tarjeta debería seguir
   en Sprint) en vez de borrarlo a ciegas. Si el flag está en `false`, omitir este paso por
   completo.

## Convenciones técnicas de implementación

La base de rama (`main`, nunca la rama de integración ni otra feature) ya está fijada en
"Reglas git" de `CLAUDE.md` y se aplica al crear el worktree (ver "Sprint" más abajo) — no se
repite aquí. El resto de las convenciones de código para cualquier maestro/formulario/CRUD
nuevo (arquitectura de capas, patrones de UI, mensajes de validación, breadcrumb/título) vive
en cada repo de servicio afectado: su `CLAUDE.md` (índice y reglas) y los `docs/` que su tabla
indica. Al planear o auditar una tarjeta que toque un maestro/CRUD, leer solo los docs de los
módulos y piezas que toca, en vez de confiar en un resumen aparte aquí — así no quedan desincronizadas si el patrón del sistema
cambia.

## Contexto de relaciones entre código (graphify)

Tools MCP de graphify para medir el impacto de un diff antes de paralelizar o auditar. Cuándo y cómo usarlas: `references/graphify.md` (leer solo si vas a usarlas).

## 1. Barrido

`python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py cards` devuelve las tarjetas no archivadas del board con
columna, tags, assignees, número y si tienen requerimiento asociado. **Ya excluye por columna**
cualquier tarjeta en Liberado (`config.columns.liberado`) o Archivado (`config.columns.archivado`)
— ver "Columnas excluidas del barrido" en `docs/flujo-entrada-y-tarjetas.md`. Esas tarjetas nunca llegan a este listado,
así que no hace falta ningún manejo especial para ellas más abajo en la máquina de estados.

**Filtra la regla de entrada**: gestiona solo tarjetas no archivadas que tengan
requerimiento asociado **o** tag `ia` (id de `config.tags.ia`). Ignora el resto.

**Filtro adicional por desarrollador** (ver `CLAUDE.md`): si
`config.developer.filter_by_assignee` es `true`, además la tarjeta debe tener
`config.developer.user_id` en `assignees` — si no, ignorarla en este barrido (aunque cumpla
la regla de arriba). Tarjeta sin ningún assignee → ignorar siempre, no tomarla igual.

Para cada tarjeta gestionada, según su columna (mapeada por `config.columns`) y tags:

### Procedimiento por columna (leer completo el archivo de la columna antes de actuar)

| Columna | Procedimiento (`references/`) | Reglas (`docs/`) |
|---|---|---|
| Backlog (analizar y redactar el plan) | `references/backlog.md` (preguntas `incompleto`, Gate 1, PDF y estimación: `references/backlog-preguntas-y-gates.md`) | `docs/flujo-backlog-y-sprint.md` |
| Plan con `Status: approved` (crear tareas, gate de tamaño) | `references/aprobacion-plan.md` | `docs/flujo-backlog-y-sprint.md` |
| Sprint | `references/sprint.md` (tarea manual que bloquea, varias tarjetas a la vez y Gate 2: `references/sprint-extras.md`) | `docs/flujo-backlog-y-sprint.md`, `docs/flujo-sprint-bloqueos-y-pruebas.md` |
| En Desarrollo (tags `bloqueo`, `error`, `auditoria`) | `references/en-desarrollo.md` | `docs/flujo-sprint-bloqueos-y-pruebas.md` |
| Por Probar y Pruebas OK | `references/por-probar-y-pruebas-ok.md` | `docs/flujo-qa-y-despliegue.md` |
| Pruebas Erróneas y Liberado | `references/pruebas-erroneas-y-liberado.md` | `docs/flujo-qa-y-despliegue.md` |
| Subcomandos de `kanban_api.py` | `references/helpers-api.md` | — |
| graphify (impacto de un diff) | `references/graphify.md` | — |

Las secciones que `CLAUDE.md`, `docs/` o los otros skills citan como "del `SKILL.md`" están ahora en `references/` (ubicarlas con `grep -rn "<título>" references/`).

**Control de consumo al delegar en subagentes** (reglas completas en `CLAUDE.md` → "Control de
consumo de tokens"): un agente por tarea, máximo 2 en paralelo y solo si tocan repos distintos;
modelo = `agent_model` de la config (hoy Sonnet, sin excepciones: ninguna tarea corre con Opus, decisión del dueño 2026-10-16; el hook `require_agent_model.py` rechaza todo `Agent` que no lo lleve; si Sonnet no termina, se parte la tarea); sin sub-subagentes; el
agente es `factory-back`/`factory-front`/`factory-taskboard` (este último si el repo de la tarea es `task-board`) (`subagent_type`; protocolo, modelo Sonnet y tope de llamadas ya incluidos; el prompt solo lleva el id del plan y el número de tarea) y lee solo su tarea y `CONTRATOS.md`,
con tope de ~30 llamadas y un solo commit por agente; una tarjeta sobre el `size_gate` se parte antes de ejecutar, y en sesión interactiva ni ella ni varias tarjetas a la vez se desarrollan: van por cola (`run_queue.py`) salvo un "hazlo aquí" explícito; sin cron que
despierte esta conversación mientras haya agentes trabajando.

**Disciplina de lectura (hilo principal y todo subagente; copiarla en cada prompt de agente)**: cada llamada
relee todo el contexto de la sesión, así que un archivo grande leído completo se paga en todas las llamadas
siguientes. Nunca leer completo un archivo de más de ~20 KB (`wc -c` antes si no se sabe): planes, `CLAUDE.md`
de repos, `DECISIONS.md`, este `SKILL.md`, servicios grandes. Se ubica con `grep -n` y se lee solo el rango con
`offset`/`limit` (típicamente 60-150 líneas). No releer lo ya leído en la misma sesión. Del `CLAUDE.md` de un
repo, leer solo la sección del módulo que se toca. Los agentes no lanzan agentes.

**Sesión interactiva: una tarjeta, y solo si cabe.** En una sesión de chat con el usuario presente no se desarrolla
una tarjeta bloqueada por el `size_gate` ni varias tarjetas a la vez: se avisa del riesgo de consumo y se propone
partirla o correrla por cola (`tasks/_scripts/run_queue.py`, una sesión limpia por tarjeta). Partirla no habilita
desarrollarla en la misma sesión. Solo con un "hazlo aquí" explícito tras el aviso.

## 2. Reporte

Al final, resumir: tarjetas vistas, gestionadas vs ignoradas, y por cada gestionada la acción
tomada. Indicar las que quedaron `Incompleto` o en Pruebas Erróneas.

**Referirse siempre a una tarjeta por su título, nunca solo por el número/id** (ej. "Tarjeta
216" está mal si el usuario no puede ver ese número en ningún lado — usar directamente el
título: **"hotfix de imágenes de producto"**, o como mucho el título seguido del id entre
paréntesis si hace falta cruzarlo con el Kanban: "hotfix de imágenes de producto (tarjeta
216)"). El usuario lee el board por nombre de tarjeta, no por id — un reporte que diga
"Tarjeta 215", "Tarjetas 217, 218, 151" sin más contexto es ilegible para él.
`kanban_api.py cards` ya trae el campo `title` de cada tarjeta; usarlo siempre al armar el
resumen. Esto aplica al resumen final del barrido y a cualquier mención de una tarjeta dentro
de ese resumen (planes creados, tarjetas movidas, bloqueadas, pendientes de aprobación, etc.)
— nunca solo dentro de comentarios que se postean en el Kanban mismo (ahí el id es redundante
porque el usuario ya está viendo la tarjeta), sino específicamente en lo que el agente le
muestra al usuario en el chat.


## Cierre normalizado

La ÚLTIMA línea de la salida final del proceso es exactamente `RESULTADO: OK` o
`RESULTADO: BLOQUEADA — <motivo>`. Opcionalmente, justo antes, una línea JSON de detalle.
Una sesión que se detiene a esperar una confirmación humana NO imprime esa línea: solo se
imprime cuando el proceso termina de verdad (así `run_queue.py` distingue "terminó" de "espera").

## Helpers de API

`scripts/kanban_api.py` encapsula auth Bearer y los endpoints (`config`, `board`, `tags`, `cards`, `card <id>`, `card-comments <id>`, `comment-card`, `move`, etc.). Lista completa y endpoints: `references/helpers-api.md`.
