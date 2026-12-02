# SEG-01 — Clientes del operador: versión mínima del maestro

Status: qa
Origen: tarjeta-manual-IA
Requirement: —
Kanban card: 367 (number SEG-01)
Branch: feature/SEG-01-367-clientes-del-operador   (misma rama en cada repo afectado)
Develop target: main
Repos afectados: back, front
Carpeta de tareas: `tasks/SEG-01-367-clientes-del-operador/`

## Objetivo
Maestro mínimo de clientes del operador (las empresas que guardan mercancía en sus bodegas) con solo lo que necesita la seguridad. Es la base de la separación por cliente (SEG-04) y de los usuarios del portal (SEG-03). Depende de BASE-01.

## Resumen para el desarrollador (sin tecnicismos)

- **Nueva opción «Clientes»** en el menú del operador, con listado (buscar, ordenar, paginar, exportar), crear, editar y cambiar estado; cada acción con su permiso, en español e inglés.
- **Datos**: NIT (único por operador; en la integración con Paco corresponde al código del tercero), razón social, nombre comercial, contacto principal (nombre, correo, teléfono) y estado.
- **Estados**: prospecto (sin acceso operativo) → activo → inactivo. Nunca se borra: se pasa a inactivo (anular).
- **Reglas**: no puede haber dos clientes con el mismo NIT dentro de un operador; un prospecto no puede tener usuarios del portal activos (la regla queda lista y la aplica SEG-03 cuando existan esos usuarios).
- **Identificador de cliente**: queda definido un identificador único de cliente que usarán todas las tablas con datos de un cliente (lo consume SEG-04).
- **Fuera de alcance**: cotizaciones, tarifario, conversión automática de prospecto a cliente, autocotización y usuarios del portal.
- Esta opción **debe quedar visible en el menú**: se agrega al menú propio del WMS (que oculta lo de la base no usado).

## Puntos de impacto detectados
- Funcionalidad nueva, sin punto de anclaje en el grafo (se agrega en `products/wms`).
- **Verificar** — menú del operador de BASE-01 (la nueva opción no se oculta) → prueba front.

## Alcance / Fuera de alcance
- SÍ: entidad `client` en la base de cada operador, migración de operador, API con `TableQueryBuilder`, pantalla con `<DataTable>`, formularios independientes, permisos `clients.*`, textos es/en, glosario.
- NO: cotizaciones, tarifario, conversión automática, usuarios del portal.

## Decisiones por confirmar (el plan ya las resuelve con la opción marcada)
1. Identificador del cliente: `client_id` uuid, llave primaria de `client` (**elegida**); las demás tablas lo llevarán como `client_id` (SEG-04). Alternativa: usar el NIT como llave (cambia de valor, descartada).
2. Estados como columna `status` con valores `prospect|active|inactive` y transición validada en el servicio (**elegida**).
3. Colisión de nombre: la base ya tiene conceptos de cliente de plataforma (`tenant`), por eso la entidad es `client` solo del operador y se documenta en el glosario (**elegida**).

## Sprints (fases)
### Sprint 1 — Back
- [ ] TASK-1 — Entidad y migración de clientes  (repo: back)
- [ ] TASK-2 — Servicio, endpoints, permisos y textos  (repo: back)
### Sprint 2 — Front
- [ ] TASK-3 — Listado de clientes  (repo: front)
- [ ] TASK-4 — Formulario adicionar/modificar y cambio de estado  (repo: front)

## Criterios de aceptación
- [ ] No se crean dos clientes con el mismo NIT en un operador.
- [ ] Un prospecto no puede tener usuarios del portal activos (regla expuesta para SEG-03).
- [ ] Anular pasa a inactivo; no hay borrado.
- [ ] Menú, acciones y textos respetan permisos y es/en.

## Validaciones requeridas (por repo)
- back: `tasks/_scripts/back-test.sh "src/products/wms/clients"`
- front: `tasks/_scripts/front-test.sh "src/products/wms/clients"`

## QA
- QA técnico requerido: no (documento suspendido por defecto)
- QA no técnico (consultor) requerido: sí (crear, NIT repetido, editar, cambiar estado, permisos por rol, idioma)

## Riesgos / Plan de rollback
- Cambiar el identificador después afecta a SEG-04 → se fija aquí y se documenta en `CONTRATOS.md`.
- Migración de operador: con `down` y probada.

## Detalle de tareas

### TASK-1 — Entidad y migración de clientes
Status: TODO
Owner: unassigned
Executor type: claude
Depends on: none
Blocks: TASK-2
Priority: P0
Sprint: Sprint 1 — Back

#### Objetivo
Tabla `client` en la base de cada operador.

#### Contexto
Crear `back/src/products/wms/clients/client.entity.ts`: `id` uuid PK, `tax_id` varchar (NIT) único, `legal_name`, `trade_name` null, `contact_name`, `contact_email`, `contact_phone` null, `status` (`prospect|active|inactive`, por defecto `prospect`), `created_at`, `updated_at`. Migración `wms-<marca>-CreateClient` (`up`/`down`) en `back/src/products/wms/migrations/`. Registrar en `wmsProduct.tenantEntities` y `tenantMigrations` (patrón de `back/src/products/example/`). Inglés, snake_case en SQL.

#### Repos afectados
##### back
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `back/src/products/wms/index.ts`, `back/src/products/wms/clients/client.entity.ts`, `back/src/products/wms/migrations/*`, su spec

#### Archivos prohibidos
- Todo fuera de `back/src/products/wms/`.

#### Criterios de aceptación
- [ ] Migración corre y revierte; NIT único verificado en PostgreSQL real.

#### Validaciones requeridas
- [ ] `tasks/_scripts/back-test.sh "src/products/wms/clients"`

### TASK-2 — Servicio, endpoints, permisos y textos
Status: TODO
Owner: unassigned
Executor type: claude
Depends on: TASK-1
Blocks: TASK-3
Priority: P0
Sprint: Sprint 1 — Back

#### Objetivo
API de clientes con listado paginado, crear, editar y cambiar estado.

#### Contexto
`back/src/products/wms/clients/`: servicio, controlador `/clients` y DTOs validados. Listado sobre `TableQueryBuilder` (`back/src/common/table-query/`; leer `docs/arquitectura/listados-y-exportacion.md`) incluida exportación. `PATCH /clients/:id/status` con transiciones permitidas: prospect→active, active→inactive, inactive→active; no existe DELETE. Menú: grupo del operador en `wmsProduct.tenantMenuGroups`, opción `clients`, acciones `listar, crear, editar, cambiar_estado` en `tenantMenuActions` (se dan al Administrador; leer `docs/arquitectura/permisos-menu-y-semillas.md`); `@RequirePermission` en cada endpoint. Errores estables `WMS_CLIENT_TAX_ID_DUPLICATED` (409) y `WMS_CLIENT_STATUS_TRANSITION_INVALID` (422) con textos es/en en `translations` (+ claves de menú y pantalla `wms.clients.*`). Montaje: el back de la base v0.4.2 ya ofrece `nestModules` en `ProductDefinition` (ver `back/src/products/example/example.module.ts`): crear `clients.module.ts` y registrarlo ahí. NO editar `src/common/errors/error-codes.ts` (archivo de la base): los códigos del producto se lanzan con `new ConflictException({ code })` / `new UnprocessableEntityException({ code })` y el filtro global resuelve `errors.<code>` desde `translations` del producto. Exponer en el servicio `canHaveActivePortalUsers(clientId)` (true solo si `status != prospect`) para SEG-03. Agregar `client` a `context/GLOSARIO_INGLES.md`. Pruebas con PostgreSQL real y limpieza.

#### Repos afectados
##### back
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `back/src/products/wms/index.ts`, `back/src/products/wms/clients/*` (service, controller, dto, spec)

#### Archivos prohibidos
- Todo fuera de `back/src/products/wms/`.

#### Criterios de aceptación
- [ ] 403 sin permiso; NIT repetido 409; transición inválida 422; sin DELETE.

#### Validaciones requeridas
- [ ] `tasks/_scripts/back-test.sh "src/products/wms/clients"`

### TASK-3 — Listado de clientes
Status: TODO
Owner: unassigned
Executor type: claude
Depends on: TASK-2
Blocks: TASK-4
Priority: P1
Sprint: Sprint 2 — Front

#### Objetivo
Pantalla índice de clientes con `<DataTable>` y breadcrumb.

#### Contexto
`front/src/products/wms/clients/`: `rutas.ts` (constantes `kebab-case`), página índice con `<DataTable>` sobre `GET /clients`, `ExportButton`, columna Acciones primera (Editar, Cambiar estado) con `code` `clients.<accion>` ocultas sin permiso; breadcrumb `Inicio > Clientes`; `PageHeaderPanel`; `LoadingScreen`; estado vacío estándar; formato regional compartido. Registrar en `front/src/products/wms/feature.tsx`: `clientRoutes` con `permission: 'clients.listar'` y `clientMenu` (grupo del operador, ícono del catálogo; la opción NO debe quedar en `hiddenClientMenuCodes`). Textos por clave `wms.clients.*`; ancho tablet y teclado probados. Leer `front/docs/arquitectura/datatable.md` y `reglas-de-diseno.md`.

#### Repos afectados
##### front
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `front/src/products/wms/feature.tsx`, `front/src/products/wms/clients/*`

#### Archivos prohibidos
- Todo fuera de `front/src/products/wms/`.

#### Criterios de aceptación
- [ ] Sin `clients.listar` no aparece ni se entra por URL; filtra, ordena y exporta.

#### Validaciones requeridas
- [ ] `tasks/_scripts/front-test.sh "src/products/wms/clients"`

### TASK-4 — Formulario adicionar/modificar y cambio de estado
Status: TODO
Owner: unassigned
Executor type: claude
Depends on: TASK-3
Blocks: none
Priority: P1
Sprint: Sprint 2 — Front

#### Objetivo
Formularios independientes de crear y editar, y acción de cambiar estado con confirmación.

#### Contexto
En `front/src/products/wms/clients/`: páginas propias (nunca modal) `adicionar` y `modificar/:id` con breadcrumb `Inicio > Clientes > Adicionar/Modificar`, acciones como botones redondos de ícono con tooltip, al guardar vuelve al listado. Campos: NIT, razón social, nombre comercial, contacto (nombre, correo, teléfono); en edición el estado se cambia solo con la acción «Cambiar estado» (`PATCH /clients/:id/status`) con confirmación explícita. Mensajes de error: el `message` del backend. Rutas protegidas con `clients.crear`/`clients.editar`. Pruebas de formulario y de permisos.

#### Repos afectados
##### front
Branch: feature/SEG-01-367-clientes-del-operador
PR target branch: main
Archivos permitidos: `front/src/products/wms/feature.tsx`, `front/src/products/wms/clients/*`

#### Archivos prohibidos
- Todo fuera de `front/src/products/wms/`.

#### Criterios de aceptación
- [ ] NIT repetido muestra el mensaje del backend; cambio de estado pide confirmación.

#### Validaciones requeridas
- [ ] `tasks/_scripts/front-test.sh "src/products/wms/clients"`

## Historial
- 2026-12-02 — orquestador — ids/rama normalizados a SEG-01-367, target main; BASE-02 NO está fusionada (bloqueada por falta de punto de montaje, resuelto en base v0.4.2 con `nestModules`); SEG-01 no depende de su código, se parte de `main`.
- 2026-12-01 — orquestador — plan redactado
