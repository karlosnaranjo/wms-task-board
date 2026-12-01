---
description: Procesa UNA sola tarjeta del Kanban en modo cola (desatendido) con el orquestador
argument-hint: <id de la tarjeta> [instrucciones del runner]
---

Invoca el skill `kanban-orchestrator` (`task-board/.claude/skills/kanban-orchestrator/SKILL.md`) procesando
**únicamente** la tarjeta indicada en `$ARGUMENTS` (id de la tarjeta y, opcionalmente, instrucciones del runner).
No barras el tablero y no preguntes nada: este modo es desatendido y sigue la sección "Flujo de cada tarjeta" de
`task-board/docs/ejecucion-por-cola.md` (léela completa antes de empezar).

Reglas de consumo: un agente por tarea, todo `Agent` con `model` = `agent_model` de `task-board/config.local.json`
(un hook rechaza otro valor), máximo 2 agentes en paralelo y solo en repos distintos, pruebas solo dirigidas,
lectura con rangos de líneas (nunca archivos completos de más de ~20 KB).

Termina siempre con un resumen de máximo 10 líneas y, como ÚLTIMA línea exacta, una de estas dos:
`RESULTADO: OK`
`RESULTADO: BLOQUEADA — <motivo corto>`

Normalmente lo lanza `task-board/tasks/_scripts/run_queue.py`, no una persona.
