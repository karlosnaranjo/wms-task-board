# TASK-3 — Listado de clientes

Status: READY_FOR_REVIEW
Owner: unassigned
Executor type: claude
Depends on: TASK-2
Blocks: TASK-4
Priority: P1
Sprint: Sprint 2 — Front
Started at: 2026-12-02T11:21:55Z
Completed at: 2026-12-02T11:23:11Z
Plan: SEG-01-367-clientes-del-operador (`plan/SEG-01-367-clientes-del-operador.md`)
Kanban checklist item: 2875

## Objetivo
Pantalla índice de clientes con `<DataTable>` y breadcrumb.

## Contexto
`front/src/products/wms/clients/`: `rutas.ts` (constantes `kebab-case`), página índice con `<DataTable>` sobre `GET /clients`, `ExportButton`, columna Acciones primera (Editar, Cambiar estado) con `code` `clients.<accion>` ocultas sin permiso; breadcrumb `Inicio > Clientes`; `PageHeaderPanel`; `LoadingScreen`; estado vacío estándar; formato regional compartido. Registrar en `front/src/products/wms/feature.tsx`: `clientRoutes` con `permission: 'clients.listar'` y `clientMenu` (grupo del operador, ícono del catálogo; la opción NO debe quedar en `hiddenClientMenuCodes`). Textos por clave `wms.clients.*`; ancho tablet y teclado probados. Leer `front/docs/arquitectura/datatable.md` y `reglas-de-diseno.md`.

## Repos afectados
### front
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `front/src/products/wms/feature.tsx`, `front/src/products/wms/clients/*`

## Archivos prohibidos
- Todo fuera de `front/src/products/wms/`.

## Criterios de aceptación
- [x] Sin `clients.listar` no aparece ni se entra por URL; filtra, ordena y exporta.

## Validaciones requeridas
- [x] `tasks/_scripts/front-test.sh "src/products/wms/clients"`

## Historial
- 2026-12-02T11:21:55Z — Claude — IN PROGRESS
- 2026-12-02T11:23:11Z — Claude — READY FOR REVIEW — commit 2d5b035
