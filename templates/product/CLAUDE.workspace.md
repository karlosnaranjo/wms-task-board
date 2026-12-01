# {{PRODUCT_NAME}} (`{{PRODUCT}}`)

Producto derivado de **kreanet-base** `{{BASE_TAG}}` (ver `BASE_VERSION` en cada repo). Vocabulario de la interfaz: el
`tenant` se muestra como «{{VOCAB_OPERATOR}}» (solo por clave i18n; el identificador `tenant` no se renombra). Reglas
de la base: un producto solo edita `src/products/index.ts` y lo suyo en `src/products/<codigo>/`; los arreglos
genéricos se hacen en la base y llegan con `/sync-base`. Puertos locales: postgres :{{PORT_PG}}, back :{{PORT_BACK}},
front :{{PORT_FRONT}}, mailpit :{{PORT_MAIL}}.

Lo que sigue es el mapa heredado de la base; ajústalo a medida que el producto crezca.

---

# CLAUDE.md — {{PRODUCT}} (raíz del workspace)

Este directorio es el **espacio de trabajo** de **{{PRODUCT}}** (empresa **Kreanet**): la plantilla compartida de los
productos nuevos (WMS de Colhilados y Reach de Kreanet) — ONCE sin nada deportivo (con la plataforma multi-cliente, los 4 diseñadores y la estructura comercial),
con puntos de extensión para que cada producto agregue lo suyo. **No es un repositorio git**: agrupa
tres repos hermanos independientes más material de contexto y el stack Docker local. Este archivo solo
enruta; el detalle de cada parte vive en el `CLAUDE.md` de cada repo, que es la fuente de verdad y **debe
mantenerse actualizado en cada cambio de comportamiento**.

Como la raíz no está versionada, la copia de este archivo que sí viaja en git es
`task-board/CLAUDE.workspace.md` (junto con el stack Docker, `.claude/settings.json` y los comandos y agentes en
`task-board/workspace/`): al editar uno, actualizar el otro. Cómo montar el workspace: `task-board/README.md`.

## Mapa del directorio

| Ruta | Qué es | Dónde está documentado |
|---|---|---|
| `back/` | Backend NestJS + TypeORM + PostgreSQL, multi-cliente (base de plataforma + una base física por cliente). Repo `kreanetdev/{{PRODUCT}}-back`, rama `main`. | [`back/CLAUDE.md`](back/CLAUDE.md) |
| `front/` | Frontend React + TypeScript (Vite, Tailwind v4, Radix). Repo `kreanetdev/{{PRODUCT}}-front`, rama `main`. | [`front/CLAUDE.md`](front/CLAUDE.md) |
| `task-board/` | Repo de **coordinación** (planes, tareas, QA, decisiones, skill `kanban-orchestrator`). Sin código de producto. Repo `kreanetdev/{{PRODUCT}}-task-board`. | [`task-board/CLAUDE.md`](task-board/CLAUDE.md), [`task-board/REPOS.md`](task-board/REPOS.md) |
| `context/` | Contexto **no versionado**: `KREANET_BASE.md` (diseño vigente de la base), `KB_EXTENSIONES.md` (qué tocan los productos y qué no), `KB-00-tarjeta.md` (serie de tarjetas KB exportada del tablero 5), `ARQUITECTURA_REACH.md` y `GLOSARIO_INGLES.md` (mapeo único español↔inglés de identificadores). | Los propios archivos |
| `docker-compose.yml` + `docker/` | Stack local: Postgres + back + front + Mailpit, con los repos montados como bind mount. | Comentarios del compose |
| `.claude/commands/` | Comandos `/` de Claude Code: `/kanban` (= `kanban-orchestrator`), `/procesar-tarjeta`, `/deploy-test`, `/release-version`. **Enlace simbólico** a `task-board/workspace/.claude/commands/` (fuente versionada). | El `.md` de cada comando |
| `.claude/agents/` | Agentes de desarrollo que el orquestador lanza por tarea: `{{PRODUCT}}-back`, `{{PRODUCT}}-front`, `{{PRODUCT}}-taskboard` (Sonnet fijo; el prompt solo lleva el id del plan y el número de tarea). **Enlace simbólico** a `task-board/workspace/.claude/agents/`. | Cada `.md` del agente |
| `.claude/settings.json` | Hook PreToolUse sobre `Agent` que exige el modelo de `agent_model`. Copia de `task-board/workspace/.claude/settings.json`. | `task-board/CLAUDE.md` |

## Qué leer según la tarea

- **Qué es la base, qué contiene y qué queda fuera** → `context/KREANET_BASE.md`. **Cómo se extiende sin editarla** → `context/KB_EXTENSIONES.md`.
- **Alcance de una tarjeta KB** → su descripción en el tablero 5 (copia exportada en `context/KB-00-tarjeta.md`).
- **Qué se construye ahora y en qué orden** → `task-board/plan/`, `task-board/tasks/`, `task-board/DECISIONS.md`.
- **Cómo está hecho el backend** → `back/CLAUDE.md`. **El frontend** → `front/CLAUDE.md`.
- **Ramas, PRs, integración, despliegue y consumo de tokens** → `task-board/REPOS.md` y `task-board/CLAUDE.md`.
- **Nomenclatura, i18n, permisos, pruebas, seguridad** → "Estándares de ingeniería" abajo y `context/GLOSARIO_INGLES.md`.

## Reglas de la base (todas las tarjetas KB)

1. **La base trae lo común** al WMS y a Reach: núcleo, seguridad, los 4 diseñadores y la estructura comercial de plataforma (planes, cotizaciones, documentos firmables, cobros, recaudos, prospectos), por fases y versiones (v0.1.0 núcleo, v0.2.0 seguridad, v0.3.0 diseñadores, v0.4.0 comercial); ofrece puntos de extensión; lo deportivo no entra.
2. **Un producto nunca edita archivos de la base** (solo `src/products/index.ts` en back y en front y su configuración); la base nunca importa código de `products/`. Una prueba automática lo verifica.
3. **No renombrar `tenant`** en el código: «operador» o «cliente» cambia solo por clave i18n.
4. **Versión de la base** con etiqueta git `vX.Y.Z` (la crea `release-version`) y archivo `BASE_VERSION` en cada producto.
5. **Todo arreglo genérico se hace primero en la base**; los productos lo reciben con `/sync-base` (KB-05).

## Reglas de diseño del sistema (se cumplen SIEMPRE, desde el primer commit de toda pantalla)

El cómo se cumple cada una está en `front/docs/arquitectura/reglas-de-diseno.md` y en `back/docs/`.

1. **Menú por permiso.** Cada opción del menú se muestra según el permiso `'<opcion>.listar'` de los roles del usuario; sin él no se ve ni se entra por URL (`RequirePermiso`). Fuente: `GET /auth/me` → `permisos`.
2. **Índice con tabla + breadcrumb.** Toda opción con CRUD abre una `<DataTable>` con sus acciones y un breadcrumb funcional `Inicio > <opción>`.
3. **Formularios independientes.** Adicionar y Editar navegan a una página propia (nunca un formulario bajo la tabla), con breadcrumb `Inicio > <opción> > Adicionar/Modificar`; al guardar se vuelve a la tabla.
4. **Acciones por permiso.** Cada acción declara su `code` `'<opcion>.<accion>'` y se oculta si el usuario no lo tiene.
5. **Columna "Acciones" primera**, siempre (la fija `<DataTable>`).
6. **Acción nueva sobre una opción existente = seeder + permiso al Administrador + gate** (`@RequirePermission` en el back, `hasPermission` en el front).
7. **Indicador de carga siempre** (`LoadingScreen`) en todo lo que carga o procesa.
8. **Modal solo para seleccionar o ver un detalle**, nunca para crear o editar un registro.
9. **Confirmación explícita antes de toda acción destructiva o irreversible.**
10. **Un solo patrón de mensaje de error/éxito**, construido sobre el mensaje ya resuelto que manda el backend.
11. **Fechas, horas, números y moneda siempre por la función de formato compartida** (`useRegionalFormat()` o `format` de la columna); nunca `toLocaleString`/`Intl.*` sueltos.
12. **Textos de estado vacío estandarizados** (un catálogo, no uno por pantalla).
13. **Un ícono = un significado**, mismo catálogo cerrado para menú y acciones de fila.
14. **Exportación con `ExportButton`**, nunca una solución a mano.
15. **Toda pantalla nueva se prueba al menos a ancho tablet/móvil.**
16. **Todo elemento interactivo operable por teclado** (se prueba, no se asume).
17. **Rutas en `kebab-case`**, constantes en el `rutas.ts` de la feature.
18. **Toda pantalla se construye solo con piezas de `design-system/ui/`**; si falta una, se agrega ahí. Ningún componente compartido asume texto en español.
19. **Encabezado fijo y enmarcado** (`PageHeaderPanel`), igual en el índice y en el formulario; el formulario lleva sus acciones como botones redondos de ícono con tooltip.
20. **Captura con `DateInput`/`TimeInput`/`MoneyInput`/`NumberInput`**, nunca `Input type="date|time|number"`; fecha de calendario = `date`, instante = `timestamptz`, monto = `numeric(18,4)` con su moneda.

## Estándares de ingeniería (se cumplen SIEMPRE)

**Nomenclatura**
- Todo identificador de código (tabla, columna, clase, DTO, servicio, variable, ruta de API) en inglés; nunca mezclar idiomas en un identificador. Glosario único en `context/GLOSARIO_INGLES.md`: toda tarea que introduce un concepto nuevo lo agrega ahí.
- `snake_case` en SQL, `camelCase` en TypeScript.

**Internacionalización (es/en)**
- Ningún texto de interfaz literal en el código: todo por clave (`t('users.title')`) resuelta contra el diccionario sembrado en base de datos.
- Todo módulo se siembra con el diccionario en **español e inglés** desde su primer commit; ninguno se da por terminado con claves faltantes.
- El catálogo de menú y de acciones guarda solo el `code`; el nombre visible sale de una clave de traducción.
- Todo mensaje de error nace en el backend como **código de error estable** (nunca string literal), se resuelve en el idioma de la sesión y la respuesta HTTP trae `{ code, message }`. El frontend solo muestra `message`; nunca mantiene su propia copia de un texto de error.

**Menú y permisos**
- La estructura del menú es un archivo de código versionado, no filas de una tabla.
- Las acciones de cada opción (Listar, Crear, Editar, Eliminar…) quedan en una tabla poblada solo por seeder.
- El permiso de un rol se guarda con dos columnas propias (`option_code`, `action_code`), nunca una FK ni un string concatenado.

**Pruebas automatizadas**
- Las pruebas del back corren contra **PostgreSQL real**, nunca contra mocks de base de datos.
- Todo test que crea un recurso externo real (base de datos, archivo, conexión) lo destruye en su limpieza, sin excepción, con una única utilidad compartida por repo (`back/src/test-utils/`). Ningún spec hace `TRUNCATE` ni borrado masivo: solo borra lo que creó.

**Seguridad (OWASP Top 10)**
- Validación de toda entrada en el backend; toda consulta parametrizada; secretos solo por variables de entorno; todo endpoint nuevo con autenticación y permiso explícitos, nunca abierto por omisión. Los tokens guardados van cifrados y con registro de accesos.

**Accesibilidad (WCAG 2.1 AA)**: todo elemento interactivo con `aria-label` o rol accesible, operable por teclado, contraste verificado.

## Reglas que cruzan repos

- **Un commit toca un solo repo.** Los cambios coordinados back + front se hacen repo por repo, cada uno con su commit.
- **CRUD estándar = `<DataTable>` (front) + `TableQueryBuilder` (back)**, juntos desde el primer commit de cualquier listado nuevo. Nunca tablas ni paginación a mano.
- **Consumo de tokens**: todo desarrollo de tarjeta pasa por el flujo de Sprint del orquestador, con un agente por tarea, lectura con rangos de líneas y tope de llamadas — reglas en `task-board/CLAUDE.md` → "Control de consumo de tokens".
- **Modelo de los agentes (obligatorio)**: todo `Agent` lleva `model` = `agent_model` de `task-board/config.local.json` (hoy `sonnet`); un hook PreToolUse lo exige y rechaza la llamada si falta o es otro (`task-board/tasks/_scripts/require_agent_model.py`). Para cambiar de modelo se edita esa clave y se corre `python3 task-board/tasks/_scripts/agent_model.py sync`. Sonnet siempre; Opus no se usa en ninguna tarea.
- Cada repo tiene su `CLAUDE.md` (índice corto, máx. 300 líneas) y su carpeta `docs/`: al cambiar comportamiento se reescribe el doc afectado (estado actual, sin IDs de tarjeta ni fechas). Este archivo solo cambia si aparece un repo o carpeta nuevo o cambia el stack local.

## Stack de desarrollo local

```bash
docker compose up -d            # Postgres :{{PORT_PG}}, back :{{PORT_BACK}}, front :{{PORT_FRONT}}, Mailpit :{{PORT_MAIL}} (la primera vez instala dependencias)
docker compose logs -f back     # o front
docker compose down             # conserva los datos de Postgres y los node_modules
```

Los repos se montan tal cual (bind mount): back y front recargan solos al editar. Los puertos del host son
distintos a los de otros proyectos para poder convivir con ellos; dentro de la red de Docker los servicios se
hablan por nombre (`postgres:5432`). Variables en `back/.env` y `front/.env` (plantillas `.env.example`).

Trampas del stack:

- `node_modules` de back y front viven en volúmenes aparte. Tras agregar una dependencia: `docker compose exec -T <servicio> npm install` **y** `docker compose restart <servicio>` (Vite/Nest cachean la resolución fallida).
- Todo script que abra la base (`npm run migrate`, seeders) se corre **dentro** del contenedor (`docker compose exec -T back npm run migrate`): desde el host, `DB_HOST=postgres` no resuelve.
- El contenedor del back corre como root y deja `back/dist/` con dueño root: para verificar tipos usar `docker compose exec -T back npx tsc --noEmit -p tsconfig.build.json`.
- Las pruebas del back usan la base de `TEST_DB_*` y crean/destruyen sus propias bases temporales (incluidas las bases de cliente que crea el alta multi-cliente); nunca comparten datos con la base de desarrollo.
- Las pruebas por tarjeta corren con `task-board/tasks/_scripts/{back,front,taskboard}-test.sh` en contenedores `{{PRODUCT}}-back`/`{{PRODUCT}}-front` sobre la red `{{PRODUCT}}_default`: requieren `docker compose build` y Postgres arriba.
