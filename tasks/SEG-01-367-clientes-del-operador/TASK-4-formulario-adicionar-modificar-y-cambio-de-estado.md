# TASK-4 — Formulario adicionar/modificar y cambio de estado

Status: READY_FOR_REVIEW
Owner: unassigned
Executor type: claude
Depends on: TASK-3
Blocks: none
Priority: P1
Sprint: Sprint 2 — Front
Started at: 2026-12-02T11:23:21Z
Completed at: 2026-12-02T11:24:17Z
Plan: SEG-01-367-clientes-del-operador (`plan/SEG-01-367-clientes-del-operador.md`)
Kanban checklist item: 2876

## Objetivo
Formularios independientes de crear y editar, y acción de cambiar estado con confirmación.

## Contexto
En `front/src/products/wms/clients/`: páginas propias (nunca modal) `adicionar` y `modificar/:id` con breadcrumb `Inicio > Clientes > Adicionar/Modificar`, acciones como botones redondos de ícono con tooltip, al guardar vuelve al listado. Campos: NIT, razón social, nombre comercial, contacto (nombre, correo, teléfono); en edición el estado se cambia solo con la acción «Cambiar estado» (`PATCH /clients/:id/status`) con confirmación explícita. Mensajes de error: el `message` del backend. Rutas protegidas con `clients.crear`/`clients.editar`. Pruebas de formulario y de permisos.

## Repos afectados
### front
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `front/src/products/wms/feature.tsx`, `front/src/products/wms/clients/*`

## Archivos prohibidos
- Todo fuera de `front/src/products/wms/`.

## Criterios de aceptación
- [x] NIT repetido muestra el mensaje del backend; cambio de estado pide confirmación.

## Validaciones requeridas
- [x] `tasks/_scripts/front-test.sh "src/products/wms/clients"`

## Historial
- 2026-12-02T11:23:18Z — Claude — IN PROGRESS
- 2026-12-02T11:23:21Z — Claude — IN PROGRESS
- 2026-12-02T11:24:17Z — Claude — READY FOR REVIEW — commit cc3f950
