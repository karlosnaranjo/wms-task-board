# TASK-1 — Entidad y migración de clientes

Status: READY_FOR_REVIEW
Owner: unassigned
Executor type: claude
Depends on: none
Blocks: TASK-2
Priority: P0
Sprint: Sprint 1 — Back
Started at: 2026-12-02T11:18:58Z
Completed at: 2026-12-02T11:19:25Z
Plan: SEG-01-367-clientes-del-operador (`plan/SEG-01-367-clientes-del-operador.md`)
Kanban checklist item: 2873

## Objetivo
Tabla `client` en la base de cada operador.

## Contexto
Crear `back/src/products/wms/clients/client.entity.ts`: `id` uuid PK, `tax_id` varchar (NIT) único, `legal_name`, `trade_name` null, `contact_name`, `contact_email`, `contact_phone` null, `status` (`prospect|active|inactive`, por defecto `prospect`), `created_at`, `updated_at`. Migración `wms-<marca>-CreateClient` (`up`/`down`) en `back/src/products/wms/migrations/`. Registrar en `wmsProduct.tenantEntities` y `tenantMigrations` (patrón de `back/src/products/example/`). Inglés, snake_case en SQL.

## Repos afectados
### back
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `back/src/products/wms/index.ts`, `back/src/products/wms/clients/client.entity.ts`, `back/src/products/wms/migrations/*`, su spec

## Archivos prohibidos
- Todo fuera de `back/src/products/wms/`.

## Criterios de aceptación
- [x] Migración corre y revierte; NIT único verificado en PostgreSQL real.

## Validaciones requeridas
- [x] `tasks/_scripts/back-test.sh "src/products/wms/clients"`

## Historial
- 2026-12-02T11:18:51Z — Claude — IN PROGRESS
- 2026-12-02T11:18:58Z — Claude — IN PROGRESS
- 2026-12-02T11:19:25Z — Claude — READY FOR REVIEW — commit 1830e59
