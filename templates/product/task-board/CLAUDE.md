# CLAUDE.md — task-board

Repo de **coordinación**: no contiene código de producto. Es el "cerebro técnico" de la
orquestación de desarrollo del proyecto (planes, decisiones, detalle de tareas, historial).
La **fuente de verdad operativa** es el **Kanban de Desarrollo del sistema administrativo**
propio de este proyecto (un board dedicado a Desarrollo, con sus columnas y tags — ver
`config.local.json`).

Este repo es hermano de los repos de servicio del proyecto (`back`, `front` —
ver `REPOS.md`), no vive dentro de ninguno. Repo: `kreanetdev/{{PRODUCT}}-task-board`; tablero **"{{PRODUCT_NAME}}"** (`board_id` 5).

## Cómo se opera

Un skill `/loop` — **`kanban-orchestrator`** — recorre el Kanban vía API REST y reacciona
según el estado de cada tarjeta (columna + tags). Se lanza manualmente o en intervalo. No hay
webhooks ni cambios en el backend admin. Toda la parametrización está en `config.local.json`
(fuera de git; ver `config.example.json`). Nada se hardcodea.

Acceso: token del bot (esquema `Authorization: Bearer <token>`) de un usuario dedicado del
admin, guardado en `admin_api.token`. API en `admin_api.base_url`.

## Reglas permanentes de este proyecto

- **Reglas de la base (todas las tarjetas KB).** (1) La base sirve a dos productos, el **WMS** (de
  Colhilados) y **Reach** (de Kreanet); ambos heredan la plataforma multi-cliente, los 4 diseñadores y la estructura
  comercial de ONCE (sin nada deportivo); lo propio de cada uno va en su carpeta con puntos de extensión, y la base se
  entrega por fases (v0.1.0 núcleo, v0.2.0 seguridad, v0.3.0 diseñadores, v0.4.0 comercial). (2) Un producto **nunca edita archivos de la base** (solo dos
  archivos de registro, `src/products/index.ts` en back y en front, y su configuración) y la base no importa código
  de productos; una prueba automática lo verifica. Diseño: `context/KB_EXTENSIONES.md`. (3) **No renombrar `tenant`**
  en el código: «operador» o «cliente» solo cambia por clave i18n. (4) Versión de la base con etiqueta git
  `vX.Y.Z` (la crea `release-version`) y archivo `BASE_VERSION`. (5) Mismos estándares de ONCE: nombres en inglés, textos es/en,
  reglas de diseño, OWASP, accesibilidad. (6) Todo arreglo genérico se hace **primero en la base**.
- **Contrato funcional = ONCE, sin lo deportivo.** La base se crea desde ONCE (repos
  nuevos, historia limpia). El diseño vigente está en `context/KREANET_BASE.md`; el comportamiento que ONCE ya
  resuelve (multi-cliente, sesión, roles, tablas, textos) es el mínimo que el plan no puede recortar, y lo
  deportivo **no entra**; los diseñadores y la estructura comercial (planes, cotizaciones, documentos firmables,
  cobros, recaudos, prospectos, referidos) sí, pero por fases (KB-06 a KB-13), no en el núcleo. El estilo visual lo manda el `design-system/`
  de la base, nunca la apariencia de un prototipo.
- **Documentación de cada repo: `CLAUDE.md` corto como índice + `docs/` que se lee solo cuando
  hace falta.** Aplica a todo repo de servicio (`back`, `front`) y a todo agente o
  sesión que cambie comportamiento:
  - **`<repo>/CLAUDE.md` es un índice** (tope: 300 líneas). Lleva:
    - qué es el repo y sus comandos;
    - el mapa de carpetas;
    - las reglas no negociables del repo;
    - una tabla "si vas a tocar X → lee `docs/...`".
    Claude lo carga completo cada vez que se trabaja en ese repo, por eso **nunca crece con cada
    tarea**. Los enlaces a `docs/` van como enlace normal, nunca con `@import`, que carga todo de
    una vez.
  - **El detalle vive en `<repo>/docs/`** (tope: 600 líneas por archivo; si se pasa, se parte con
    el mismo prefijo):
    - `docs/arquitectura/*.md` para las piezas transversales;
    - `docs/modulos/*.md`, un archivo por módulo o funcionalidad.
  - **Cada doc describe el estado ACTUAL**: qué hace, archivos clave, modelo de datos,
    endpoints o pantallas con su permiso, reglas, errores, trampas vigentes y pruebas. Al cambiar
    comportamiento se **reescribe** la parte afectada; nunca se agrega una bitácora al final.
  - **Prohibido en `CLAUDE.md` y `docs/`** (eso ya vive en el commit, `CHANGELOG.md` y
    `plan/completed/`):
    - IDs de tarjeta, tarea o plan, y fechas;
    - "se verificó en vivo";
    - narración de lo que se hizo o de quién lo pidió;
    - renombres y versiones anteriores;
    - bugs ya corregidos. Si la trampa puede repetirse, se escribe como regla en "Trampas".
  - **Módulo nuevo** = `docs/modulos/<modulo>.md` nuevo + una fila en la tabla del `CLAUDE.md`.
    El `CLAUDE.md` solo cambia por eso, por un comando nuevo o por una regla transversal nueva.
  - **Repo nuevo**: la primera tarea de su primer sprint corre `/init` y deja el `CLAUDE.md` con
    esta forma de índice (más su carpeta `docs/`) antes de seguir con el resto (ver `REPOS.md`,
    "repo nuevo").
  - **Antes de commitear documentación**, correr
    `python3 .claude/skills/kanban-orchestrator/scripts/check_docs_size.py`. Revisa los topes y
    señala IDs de tarjeta o fechas que se colaron; si reporta algo, se corrige antes del commit.
  - Los comentarios del código que todavía citan "`<repo>/CLAUDE.md` → <sección>" apuntan a un
    tema que ahora está en `<repo>/docs/`. Se busca el nombre de la sección con `grep -r` en
    `docs/` y, si se toca ese archivo de código, se actualiza la cita.
- **CRUD estándar de este proyecto: `<DataTable>` en frontend + `TableQueryBuilder` en
  backend, juntos, desde el primer commit.** Ninguna pantalla de listado nueva construye su
  propia tabla a mano (paginación, orden o filtros propios): siempre sobre el `<DataTable>`
  compartido del front (ver `front/CLAUDE.md` → tabla de docs). Y ningún endpoint de listado
  nuevo devuelve un arreglo plano sin paginar, filtrar ni ordenar en el servidor: siempre sobre
  `TableQueryBuilder` (`back/src/common/table-query/`, ver `back/docs/arquitectura/
  listados-y-exportacion.md`). Son una sola regla con dos mitades: el análisis de cualquier
  tarjeta con una pantalla de listado contempla ambas desde el plan.
- **Verificar en `main` antes de dar algo por reusable.** Antes de que un plan dé por construida
  una pieza de otra tarjeta (módulo de negocio o infraestructura), confirmar que llegó a `main`
  (`git branch --merged main` o `git show main:<ruta>`). Nunca darlo por hecho por la columna
  del Kanban ni por lo que diga otro plan. Si la pieza solo existe en una rama, la tarea que
  depende de ella queda bloqueada hasta que esa rama se fusione.

## Tablero (board de Desarrollo)

El board tiene un área de Desarrollo con las columnas de abajo. Los **nombres de columna
visibles** en el admin de este proyecto pueden ser distintos — lo que importa es el **mapeo
de claves** en `config.columns` (mismo contrato en todo este repo y en el skill):

| Clave (`config.columns.*`) | Rol |
|---|---|
| `backlog` | Entrada: análisis técnico / preguntas |
| `sprint` | Plan aprobado: tareas creadas, agentes desarrollan |
| `en_desarrollo` | Pruebas locales del desarrollador (manual) |
| `por_probar` | Integración: merge automático a la rama de integración + sync del servidor de pruebas |
| `pruebas_erroneas` | Fallos de QA / merge roto — la IA corrige automáticamente los defectos marcados Falla/Error en el Excel **QA Consultor** de la tarjeta, sin esperar autorización humana explícita; sigue leyendo comentarios viejos solo por compatibilidad con tarjetas previas a esa convención (ver `docs/flujo-qa-y-despliegue.md`) |
| `pruebas_ok` | Cierre: tareas DONE (el plan ya está en `completed/`) |
| `liberado` | Final — **excluida del barrido** (ver "Columnas excluidas del barrido" abajo) |
| `archivado` | Descartadas manualmente por un humano — **excluida del barrido** (columna del admin, no forma parte del flujo del orquestador) |

Tags (`config.tags.*`): `ia`, `incompleto`, `analisis`, `release`, `error`, `bloqueo` (ver
"Tareas manuales y tarjetas bloqueadas"), `auditoria` (ver "Auditoría automática de entrega"
más abajo).

**Reportar tarjetas al usuario siempre por título, nunca solo por número/id**: el usuario lee
el board del admin por nombre de tarjeta, no tiene forma de saber qué título corresponde a un
id interno sin abrir el Kanban. Cualquier resumen que un agente le muestre en el chat (barrido,
despliegue a pruebas, liberación de versión, creación manual de tarjetas, etc.) debe nombrar la
tarjeta por su **título** — el id es aceptable únicamente como dato extra entre paréntesis si
hace falta cruzarlo con el board ("hotfix de imágenes de producto (tarjeta 216)"), nunca como el
único identificador. `kanban_api.py cards`/`card <id>` ya traen el campo `title`. Esto no aplica
a los comentarios que se postean dentro del Kanban mismo (ahí el usuario ya está viendo la
tarjeta y el id es redundante) — es específicamente para lo que el agente le muestra en la
conversación.

## Flujo del barrido (resumen — el detalle está en `docs/`)

El orquestador procesa cada tarjeta gestionada según su columna. **Antes de actuar sobre una
columna, lee COMPLETO el doc de esa columna** (no antes: cargarlos todos de entrada es justo lo
que se quiere evitar).

| Si vas a tocar / procesar… | Lee |
|---|---|
| Qué tarjetas toma el barrido, filtros, comentarios y preguntas, **crear tarjetas desde una sesión** | `docs/flujo-entrada-y-tarjetas.md` |
| **Backlog** (análisis, plan, aprobación) y **Sprint** (worktrees, ejecución de tareas, cierre y QA) | `docs/flujo-backlog-y-sprint.md` |
| Tag `bloqueo`, desarrollo en paralelo, **pruebas dirigidas**, tags `error`/`auditoria` en En Desarrollo | `docs/flujo-sprint-bloqueos-y-pruebas.md` |
| **Por Probar**, **Pruebas Erróneas**, despliegue manual a pruebas, **Pruebas OK** | `docs/flujo-qa-y-despliegue.md` |
| **Ejecutar una serie de tarjetas sin parar** (una sesión limpia por tarjeta, colas en `tasks/_queues/`) | `docs/ejecucion-por-cola.md` |

Recorrido de una tarjeta (una línea por columna):

1. **Backlog** → análisis y plan en `plan/`; tag `analisis` apenas el plan está en disco; sin `Status: approved` el agente no hace nada más.
2. **Sprint** → plan aprobado: se quita el tag `analisis`, se crean tareas y checklist, la tarjeta pasa a Sprint y recién ahí se crean worktrees y se desarrolla.
3. **En Desarrollo** → el agente termina las tareas `claude`, corre pruebas dirigidas, documenta, genera QA y pushea; desde ahí es turno manual del desarrollador.
4. **Por Probar** → despliegue a pruebas (con confirmación del lote) y tag `release`.
5. **Pruebas Erróneas** → corrección de defectos de QA; vuelve a En Desarrollo.
6. **Pruebas OK** → plan `done`; **Liberado** solo lo mueve `release-version`.

## Control de consumo de tokens (reglas permanentes — DEC-006)

El consumo de una tarjeta lo manda el **número de llamadas de cada agente × el contexto que
arrastra**, no solo el código que escribe. Por eso, siempre:

- **Todo desarrollo de tarjeta pasa por el flujo de Sprint del orquestador** (con su `size_gate`
  y el checkpoint cada `checkpoint_every_tasks` tareas). Prohibido armar cadenas manuales de
  agentes por fuera (scripts ad hoc, auditorías por cron que despierten la conversación). **Única excepción
  aprobada por el dueño: `tasks/_scripts/run_queue.py`**, que abre una sesión limpia de `/kanban` por tarjeta (cada una
  sigue este mismo flujo) para desarrollar series de tarjetas sin parar — ver `docs/ejecucion-por-cola.md`.
- **Tarjeta que supera el `size_gate`** (más de 8 tareas `claude` o más de 2 repos): se parte en
  tarjetas más chicas (por repo/dominio) antes de ejecutar; no se lanza completa.
- **Un agente por tarea, máximo 2 en paralelo, y solo si tocan repos distintos.** **Modelo por tipo
  de tarea, no por prueba y error** (un error silencioso del back no lo detectan las pruebas):
  **Sonnet siempre**, sin excepciones (decisión del dueño 2026-10-16: **ninguna tarea corre con Opus**, tampoco permisos,
  seguridad ni migraciones). El nombre del modelo vive en `config.local.json` → `agent_model` y un hook PreToolUse sobre
  `Agent` (`tasks/_scripts/require_agent_model.py`) rechaza todo lanzamiento sin ese `model` (DEC-011); cambiar de modelo =
  editar la clave y correr `python3 tasks/_scripts/agent_model.py sync` (alinea el frontmatter de `workspace/.claude/agents`).
  Si Sonnet no termina, la tarea se parte y sigue otro agente Sonnet.
- **Sesión interactiva** (DEC-011): una tarjeta sobre el `size_gate`, o varias tarjetas a la vez, no se desarrollan en la
  sesión de chat — se parten si hace falta y se corren por cola (`run_queue.py`, una sesión limpia por tarjeta). Solo se
  desarrolla en la sesión con un "hazlo aquí" explícito del dueño tras el aviso de consumo.
- **Disciplina de lectura** (también en `PROMPT_TARJETA.md`): nunca leer completo un archivo de más de ~20 KB (planes,
  `CLAUDE.md` de repos, `DECISIONS.md`, repositorios/servicios grandes); `grep -n` + `Read` con `offset`/`limit`; no releer
  lo ya leído; un agente nunca espera en segundo plano ni entrega reportes "provisionales".
- **Los agentes no lanzan agentes** (sin sub-subagentes) y **no leen PDFs renderizados**: usan el
  adjunto `.md` o el texto extraído una vez en `context/`.
- **Lectura dirigida**: un agente lee su `TASK-N.md`, el `CONTRATOS.md` y el `CLAUDE.md` de su
  repo, y solo los `docs/` que esa tabla indique — nunca este archivo ni el plan completos
  (el protocolo vive en los agentes `{{PRODUCT}}-back`, `{{PRODUCT}}-front` y `{{PRODUCT}}-taskboard` de `workspace/.claude/agents/`: se lanzan con `subagent_type` y un prompt de 3 líneas — plan, número de tarea y qué entregar —, sin brief por tarjeta). Pruebas solo las de su tarea, con resumen corto.
- **Tareas chicas**: cada TASK cabe en una pasada (~25 llamadas, un dominio, ~6 archivos; ver "Tamaño de cada tarea" en `references/backlog.md`) y trae su bloque `## Contexto`.
- **Tope de llamadas por agente (~30, un solo commit)**: al llegar, commitea lo hecho, anota el estado en
  `CONTRATOS.md` y reporta; la tarea se continúa en un agente nuevo (no se rehace).
- **Reanudar, no rehacer**: antes de redactar o ejecutar, buscar lo ya existente (`plan/`,
  `plan/completed/`, `git status`/`git log` del worktree).
- **Auditorías automáticas (Gate 1 y 2) apagadas** (`flags.enabled=false`), y sin barrido por
  cron mientras haya agentes trabajando.
- Medir: al cerrar cada tarea, anotar tokens y llamadas del agente en su `CONTRATOS.md`; si una
  tarea pasa de ~200 mil tokens, partir la siguiente.

## Estados válidos de tarea/plan

`TODO | IN_PROGRESS | BLOCKED | READY_FOR_REVIEW | DONE | CANCELLED` (tareas);
`draft | analysis | approved | in_progress | qa | done` (planes).

## Reglas git

- Rama por plan: `feature/<ID-DEL-PLAN>-<slug>`, misma en cada repo afectado. Ver `REPOS.md`.
- **Base de creación de rama**: `main` en todos los repos que la tengan. Queda prohibido crear
  ramas nuevas de planes desde la rama de integración (`develop_branch`) o desde otra rama
  feature/fix/release. Si un repo no tiene `main`, la excepción debe estar documentada en el
  plan y en la tarjeta antes de crear la rama.
- Integración contra la rama de integración (`develop_branch`) donde exista.
- Conventional Commits en inglés. Nunca mezclar cambios de otra tarea en una rama.
- Nunca modificar archivos de otro servicio en el mismo commit (regla cross-servicio).
- **Ejecución en worktree, nunca en el checkout compartido**: la rama de un plan en Sprint se
  desarrolla en un git worktree dedicado por tarjeta (`.dev-wt/<ID-DEL-PLAN>-<slug>/<repo>`),
  nunca en el checkout principal de cada repo de servicio. Mismo patrón que reusan los
  skill de liberación de versión (`.release-wt/`). Esto
  es lo que permite que 2 o más tarjetas en Sprint avancen en paralelo sin que una pise la
  rama de la otra ni el checkout compartido. Requiere `sprint_execution.flags.enabled=true`
  en `config.local.json` (apagado por defecto en este proyecto hasta que el usuario lo active
  a propósito — mientras esté apagado, la rama de un plan en Sprint se crea directamente en
  el checkout compartido, tal como cualquier otro flujo git manual).

## Archivos clave

- `config.local.json` — IDs, URL, token y parámetros de deploy (fuera de git). Plantilla:
  `config.example.json`.
- `.claude/skills/kanban-orchestrator/` — el orquestador de barrido (este skill).
- `docs/conector-de-tablero.md` — contrato del conector de tablero (`board_connector.py`) y conector `admin`; `kanban_api.py` despacha por él.
- `docs/conector-archivos.md` — conector `files`: tablero en archivos (`board/`), formato de tarjeta y configuración.
- `docs/conector-factory.md` — conector `factory` (motor común, **no usado** aquí: el tablero de {{PRODUCT}} es el `admin`).
- `docs/relanzado-de-cola.md` — relanzado de una tarjeta: parámetros, `runnerFeatures` y soporte del ejecutor.
- `docs/errores-qa-archivo.md` — errores de QA en `qa/<carpeta>/errores.md` y subcomandos `kanban_api.py qa-errors`.
- `docs/contrato-bloqueo-cola.md` — contrato del bloqueo: `cards[i].block = {code, detail}`, catálogo de códigos y línea `RESULTADO: BLOQUEADA [codigo] — motivo`.
- `.claude/skills/kanban-orchestrator/scripts/project_stages.py` — etapas usadas y ramas main/integración del perfil (`develop` por omisión); lo consumen los scripts de deploy-test y `kanban_api.py profile stages|branches`.
- `engine-manifest.json`, `.claude/skills/kanban-orchestrator/scripts/engine_sync.py` y `docs/motor-comun.md` — motor común compartido: qué es motor y qué es del proyecto, `engine-lock.json` y `engine_sync.py status|sync|lock`.
- `docs/receta-de-alta.md` y `.claude/skills/kanban-orchestrator/scripts/new_project.py` — receta de alta de un proyecto nuevo y generador del esqueleto del task-board.
- `docs/perfil-de-proyecto.md` — perfil por proyecto (`project-profile.json`, `KANBAN_PROFILE`): esquema, relación con `config.local.json` y `kanban_api.py profile show|validate`.
- `.claude/skills/kanban-orchestrator/scripts/suite_runner.py` — punto de entrada único
  para correr pruebas (DEC-005): candado global, chequeo de salud (Postgres + memoria),
  tiempo máximo y `--mode full` (antes de publicar). Por tarjeta **solo se corren los archivos
  de prueba que la tarjeta creó o cambió** (DEC-009), con `tasks/_scripts/*-test.sh "<patrones>"`;
  nunca `--mode targeted` ni la suite completa ni pruebas de otras tarjetas.
  Config en `config.local.json → test_suite`. Lo usan el orquestador (validación dirigida
  por tarjeta) y `/deploy-test` (Fase 2c, suite completa antes de publicar).
- `.claude/skills/deploy-test/` — despliegue a pruebas. La configuración sale del perfil (`environments.test`) y,
  si no, de `deploy_pruebas`; con `test: null` el paso se omite (exit 3); sin ninguna, se niega con un mensaje claro.
- `.claude/skills/release-version/` — liberación de versiones a `main` (versión unificada back + front,
  changelog, tag `vX.Y.Z`); versión unificada o por repo y borrado opcional de ramas fusionadas según `release.*`
  del perfil (`docs/perfil-de-proyecto.md`).
- `.claude/skills/deploy-production/` — despliegue opcional a producción tras liberar (`environments.production` del
  perfil; confirmación explícita, comprobaciones y reversa; sin configuración se omite, exit 3).
- `tasks/_scripts/tests/` — pruebas del ejecutor de colas (`run_queue.py`, `queue_*.py`); correrlas con
  `python3 -m unittest discover -s tasks/_scripts/tests -p "test_queue_*.py"` (detalle en `docs/ejecucion-por-cola.md`).
- `.claude/skills/kanban-orchestrator/scripts/graphify_diff_impact.py` — servidor MCP
  (`graphify-diff-impact`) opcional que da impacto de un diff sobre un grafo de graphify. **{{PRODUCT}} no usa
  graphify**: tratar sus tools como no disponibles, no como un error.
- `agent/` — Agente de Trabajo (el mismo programa de Factory; Python, solo biblioteca estándar): corre en la máquina del
  desarrollador (en Luna, el usuario `dev-base`), reclama trabajos de Factory y ejecuta procesos y colas de este proyecto; pruebas con
  `python3 -m unittest discover -s agent/tests -t .` (detalle en `docs/agente-de-trabajo.md`).
- `REPOS.md` — los repos de servicio del proyecto, ramas default, convención de ramas.
- `CLAUDE.workspace.md` + `workspace/` — fuente versionada del `CLAUDE.md` de la **raíz del
  workspace** (la carpeta padre `{{PRODUCT}}/` que agrupa `back/`, `front/`, `context/` y este repo, y que no
  es un repo git) y del stack Docker local (`docker-compose.yml`, `node-dev.Dockerfile`).
  Ese `CLAUDE.md` raíz es el mapa que enruta a la documentación de cada repo; se copia a
  `../CLAUDE.md` al montar el workspace (ver "Cómo montar el workspace" en `README.md`) y
  debe mantenerse idéntico a la copia de la raíz.
- `DECISIONS.md` / `RISKS.md` / `BLOCKED_TASKS.md` — gobernanza.
- **Tarjeta permanente "Mantenimiento de pruebas — suite automática"** (id en `test_suite.maintenance.card_id`,
  hoy sin crear; columna "En Desarrollo", rama fija `fix/mantenimiento-pruebas` por repo desde `origin/main`) — ahí
  van los fallos que la validación dirigida descarta como "no es de esta tarjeta" (ver
  `docs/flujo-sprint-bloqueos-y-pruebas.md`, "Validación dirigida de pruebas") y los choques entre tarjetas que la
  suite completa de `/deploy-test` detecta. Nunca se mueve de columna ni lleva tag `ia`.
- `plan/` — solo planes **activos**: sin aprobar (`draft`/`analysis`) o aprobados con
  desarrollo pendiente o en curso (`approved`/`in_progress`). Al cerrar el sprint (tareas al
  100% + documento de QA adjunto) el plan y sus acompañantes pasan a `plan/completed/`
  (`Status: qa`, y `done` al llegar a Pruebas OK). El barrido nunca escanea `plan/completed/`.
- `tasks/`, `qa/_templates/` — artefactos del flujo.
