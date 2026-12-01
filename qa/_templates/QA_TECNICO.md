# QA Técnico — <ID-DEL-PLAN> — <título>

Documento para el **desarrollador**. Se genera al terminar todas las tareas del plan y se
adjunta a la tarjeta como **PDF** (`POST kanban/cards/{card}/attachments`) — solo si
`qa_docs.flags.generate_technical_doc=true` (apagado por defecto en este proyecto; el flujo
estándar solo usa el QA Consultor). Antes de mover la tarjeta de "En Desarrollo" → "Por
Probar", el desarrollador valida cada caso de abajo.

## Alcance probado
- Repos/ramas: <feature/...>
- Funcionalidades cubiertas por el plan: <resumen>

## Casos de prueba

| # | Funcionalidad | Pasos / endpoint | Resultado esperado | Resultado | Notas |
|---|---|---|---|---|---|
| 1 | <qué> | <request / acción técnica> | <respuesta/estado esperado> | OK / Falla | |
| 2 | | | | | |

## Pruebas automáticas
- <repo-backend>: `<comando de test del repo>` → debe pasar
- <repo-frontend>: `<comando de test del repo>` → debe pasar
- <otros repos>

## Verificaciones de integración / regresión
- [ ] No rompe <flujo existente relacionado>
- [ ] Migraciones aplican y revierten sin error (si aplica)

## Auditoría automática de entrega

<!--
Gate 2 (SKILL.md, "Auditoría automática de entrega"). Solo corre si `sprint_audit.flags.
enabled` está en true (apagado por defecto en este proyecto). Un subagente independiente
revisó el código/pruebas reales del worktree contra los criterios de aceptación del plan y
sus tareas antes de cerrar el sprint. Si Estado = OBSERVACIONES PENDIENTES, la tarjeta quedó
con el tag Auditoría y un hilo "### AUDITORIA-PENDIENTE #<n>" por cada hallazgo sin resolver
— ver esos hilos en la tarjeta para el detalle y el mecanismo de autorización
(Corregir/Corregido).
-->

Estado: APROBADO | OBSERVACIONES PENDIENTES
Intentos usados: <N> / <sprint_audit.max_attempts>

### Hallazgos sin resolver (si Estado = OBSERVACIONES PENDIENTES)
| # | Tipo | Archivo / tarea | Qué falta |
|---|---|---|---|
| 1 | criterio-incumplido / cobertura-test / conflicto-funcional | | |

## Tareas manuales pendientes

<!-- Solo si el plan tuvo tareas con Executor type distinto de "claude" (tasks/_template.md)
— el agente nunca las ejecuta. Una fila por tarea, nombrada por su TÍTULO (nunca solo
"TASK-N"). Si no hubo ninguna, borrar esta sección entera antes de generar el PDF. -->

| Tarea | Quién la hace | Qué falta | Bloquea alguna otra tarea |
|---|---|---|---|
| <título de la tarea> | <human / copilot / codex / other> | <qué falta hacer, en concreto> | <título de la tarea claude que espera, o "no"> |
