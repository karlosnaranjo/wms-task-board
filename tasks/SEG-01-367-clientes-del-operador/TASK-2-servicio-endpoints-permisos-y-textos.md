# TASK-2 — Servicio, endpoints, permisos y textos

Status: READY_FOR_REVIEW
Owner: unassigned
Executor type: claude
Depends on: TASK-1
Blocks: TASK-3
Priority: P0
Sprint: Sprint 1 — Back
Started at: 2026-12-02T11:19:32Z
Completed at: 2026-12-02T11:21:46Z
Plan: SEG-01-367-clientes-del-operador (`plan/SEG-01-367-clientes-del-operador.md`)
Kanban checklist item: 2874

## Objetivo
API de clientes con listado paginado, crear, editar y cambiar estado.

## Contexto
`back/src/products/wms/clients/`: servicio, controlador `/clients` y DTOs validados. Listado sobre `TableQueryBuilder` (`back/src/common/table-query/`; leer `docs/arquitectura/listados-y-exportacion.md`) incluida exportación. `PATCH /clients/:id/status` con transiciones permitidas: prospect→active, active→inactive, inactive→active; no existe DELETE. Menú: grupo del operador en `wmsProduct.tenantMenuGroups`, opción `clients`, acciones `listar, crear, editar, cambiar_estado` en `tenantMenuActions` (se dan al Administrador; leer `docs/arquitectura/permisos-menu-y-semillas.md`); `@RequirePermission` en cada endpoint. Errores estables `WMS_CLIENT_TAX_ID_DUPLICATED` (409) y `WMS_CLIENT_STATUS_TRANSITION_INVALID` (422) con textos es/en en `translations` (+ claves de menú y pantalla `wms.clients.*`). Montaje: el back de la base v0.4.2 ya ofrece `nestModules` en `ProductDefinition` (ver `back/src/products/example/example.module.ts`): crear `clients.module.ts` y registrarlo ahí. NO editar `src/common/errors/error-codes.ts` (archivo de la base): los códigos del producto se lanzan con `new ConflictException({ code })` / `new UnprocessableEntityException({ code })` y el filtro global resuelve `errors.<code>` desde `translations` del producto. Exponer en el servicio `canHaveActivePortalUsers(clientId)` (true solo si `status != prospect`) para SEG-03. Agregar `client` a `context/GLOSARIO_INGLES.md`. Pruebas con PostgreSQL real y limpieza.

## Repos afectados
### back
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `back/src/products/wms/index.ts`, `back/src/products/wms/clients/*` (service, controller, dto, spec)

## Archivos prohibidos
- Todo fuera de `back/src/products/wms/`.

## Criterios de aceptación
- [x] 403 sin permiso; NIT repetido 409; transición inválida 422; sin DELETE.

## Validaciones requeridas
- [x] `tasks/_scripts/back-test.sh "src/products/wms/clients"`

## Historial
- 2026-12-02T11:19:32Z — Claude — IN PROGRESS
- 2026-12-02T11:21:46Z — Claude — READY FOR REVIEW — commit 0b278bf
