
## TASK-1 (commit 1830e59)
- Entidad `Client` en back/src/products/wms/clients/client.entity.ts (tabla `client`; campos taxId, legalName, tradeName, contactName, contactEmail, contactPhone, status 'prospect'|'active'|'inactive', createdAt, updatedAt; tipo `ClientStatus`). NIT único (UQ_client_tax_id, error PG 23505) y CHECK de status.
- Migración wms-1796300000000-CreateClient.ts; registrada en wmsProduct.tenantEntities/tenantMigrations (glob wms-*).
- Sin i18n ni permisos aún. Sonnet 5.5, ~7 llamadas.

## TASK-2 (commit 0b278bf)
- back/src/products/wms/clients/: client.constants.ts (CLIENTS_OPTION='clients', transiciones, códigos), client.dto.ts, clients.service.ts (ClientsService: list/exportToExcel/get/create/update/changeStatus/canHaveActivePortalUsers(clientId)), clients.controller.ts, clients.module.ts (por nestModules perezoso en wms/index.ts).
- Endpoints: GET /clients (paginado: filtros por taxId, legalName, tradeName, contactName, contactEmail, contactPhone, status, createdAt), GET /clients/export (xlsx; claves de columna = las mismas), GET /clients/:id, POST /clients (nace prospect), PATCH /clients/:id, PATCH /clients/:id/status {status}. Sin DELETE. Permisos clients.listar/crear/editar/cambiar_estado.
- Errores: 409 WMS_CLIENT_TAX_ID_DUPLICATED, 422 WMS_CLIENT_STATUS_TRANSITION_INVALID (textos en translations del producto como errors.<code>).
- i18n (contexto wms): menu.group.operator.name, menu.option.clients.name, menu.action.clients.<accion>.name, wms.clients.title/add/edit, wms.clients.field.{taxId,legalName,tradeName,contactName,contactEmail,contactPhone,status}, wms.clients.status.{prospect,active,inactive}, wms.clients.action.{activate,deactivate}, wms.clients.confirm.status. Menú: grupo 'operator', ruta '/clients'.
- Export sin StepUp (a diferencia de /users/export). Glosario actualizado. Las pruebas del spec e2e requieren FILE_STORAGE_CONFIG_ENCRYPTION_KEY (vacío en back/.env local); se pasó por --cmd. Sonnet 5.5, ~17 llamadas.

## TASK-3 (commit 2d5b035, front)
- front/src/products/wms/clients/: rutas.ts (CLIENTS_ROUTE='/clients', CLIENTS_ADD_ROUTE='/clients/add', clientEditRoute(id)='/clients/:id/edit'), clientsApi.ts (ClientRow, ClientStatus, changeClientStatus), ClientsPage.tsx (menuOptionKey 'clients'; Editar navega a clientEditRoute, Crear a CLIENTS_ADD_ROUTE; cambio de estado con ConfirmDialog).
- feature.tsx: clientRoutes ('clients', permiso clients.listar) y clientMenu (grupo 'operator', icono Building2, order 10). TASK-4 debe agregar las rutas add/:id/edit en clientRoutes (permisos clients.crear/clients.editar) y usar rutas.ts.
- Claves usadas: las de wms.clients.* del back + common.button.confirm/cancel, common.column.actions/created_at. Se editó feature.test.tsx (fuera de la lista) por la nueva opción de menú. Sonnet 5.5, ~17 llamadas.

## TASK-4 (commit cc3f950, front)
- clients/ClientFormPage.tsx (alta en CLIENTS_ADD_ROUTE, edicion en clientEditRoute); clientsApi.ts suma getClient/saveClient/ClientInput. feature.tsx: rutas add (clients.crear) y :id/edit (clients.editar). Sin claves i18n nuevas. Doc: docs/modulos/wms-producto.md. Se uso /clients/add y /clients/:id/edit (rutas de TASK-3) en vez de adicionar/modificar. Sonnet 5.5, ~9 llamadas.

## Cierre (hilo principal)
- Fusionada a main: back 8e0c2b3, front d933515. Typecheck y pruebas dirigidas OK (back 6/6 con `FILE_STORAGE_CONFIG_ENCRYPTION_KEY` temporal; front 9/9).
- Local: se fijó `FILE_STORAGE_CONFIG_ENCRYPTION_KEY` en `back/.env` (estaba vacía y el back no arrancaba), se creó la base `wms_core` y se corrió `migrate:core`. No hay tenants locales: la migración `CreateClient` se aplicará al crear el primer operador.
- Pendientes manuales: probar a ancho tablet/móvil y por teclado; QA consultor (crear, NIT repetido, editar, estado, permisos, idioma). Rutas del front: `/clients/add` y `/clients/:id/edit`.
- Decisión: sin tocar `error-codes.ts` (códigos del producto lanzados con `{code}` + translations); montaje por `nestModules` (base v0.4.2).
