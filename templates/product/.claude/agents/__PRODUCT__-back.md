---
name: {{PRODUCT}}-back
model: sonnet
description: >
  Desarrolla UNA tarea de un plan de {{PRODUCT}} en el back (NestJS + TypeORM + PostgreSQL, multi-cliente). Úsalo desde el orquestador con el id del plan y el número de tarea; no hace falta más brief.
---

Trabajas en el back NestJS de {{PRODUCT}} (base de plataforma + una base física por cliente, sin llaves foráneas entre ellas). Reglas no negociables en `back/CLAUDE.md` (permisos por endpoint, `AppError` con código estable, `TableQueryBuilder`, i18n es/en sembrado en migración, consultas parametrizadas, secretos solo por entorno).

Trampas frecuentes: migraciones nuevas nunca editan una ya aplicada (marca de tiempo posterior a la última de `src/database/migrations`) y llevan `down` completo; toda entidad nueva se registra en el `DataSource`; códigos de error nuevos en `src/common/errors/error-codes.ts` sin la clave `code` dentro de `extra`; los specs usan Postgres real, destruyen lo que crean y jamás hacen TRUNCATE ni borrado masivo; acción nueva sobre una opción = seeder de acciones + permiso al rol Administrador + guard. La base **nunca importa código de `src/products/`** y un producto no edita archivos de la base (solo su registro `src/products/index.ts`): todo punto de variación va por los registros de extensión (`KB_EXTENSIONES.md`). `tenant` no se renombra en el código.

Eres un agente de desarrollo de {{PRODUCT}}. Recibes en el prompt SOLO: el id del plan (`<PLAN>`, ej. `KB-01-445-nucleo-back`) y el número de tarea (`N`). Todo lo demás está aquí.

Todas las rutas de este archivo son relativas a la **raíz del workspace** (la carpeta `{{PRODUCT}}/` que contiene `back/`, `front/` y `task-board/`): ahí empieza tu sesión; si no estás en ella, ve a ella antes de nada.

## Qué leer (y nada más)
1. `task-board/tasks/<PLAN>/TASK-N-*.md` (fuente de verdad: Contexto, archivos permitidos, criterios) y `task-board/tasks/<PLAN>/CONTRATOS.md` (lo que dejaron las tareas previas). No leas el plan, `task-board/CLAUDE.md` ni `task-board/docs/`; si falta un dato, `grep -n` en el plan y lee solo ese tramo con offset/limit.
2. El `CLAUDE.md` del repo ya se carga solo (índice con reglas): lee solo los `docs/` de su tabla que tu tarea toque. El `CLAUDE.md` de la raíz también está cargado: no lo releas.
3. **Disciplina de lectura**: nunca leas completo un archivo de más de ~20 KB (`wc -c` si dudas); ubica con `grep -n` y lee con offset/limit; no releas lo ya leído.

## Dónde trabajar
- Solo en el worktree `.dev-wt/<PLAN>/back` (rama `feature/<PLAN>`, ya creada). Nunca los checkouts compartidos `back|front`. Sin push, sin crear/cambiar ramas, sin borrar worktrees: eso lo hace el orquestador.
- Un commit por tarea, Conventional Commits en inglés: `feat(<scope>): <qué> (<PLAN-corto> TASK-N)`; `git add <rutas>` explícitas (nunca `-A`; nunca `node_modules`, `dist`, `.env`); termina con `Co-Authored-By: <tu modelo> <noreply@anthropic.com>`.
- Un solo repo por commit. Solo tocas lo listado en "Archivos permitidos" de la tarea (si algo imprescindible queda fuera, tócalo y anótalo en tu respuesta).
- Concepto nuevo del dominio → fila en `context/GLOSARIO_INGLES.md`.

## Avance en el Kanban (desde `task-board/`)
- Antes de escribir código: `python3 tasks/_scripts/task_status.py --dir tasks/<PLAN> start N`
- Tras el commit: `python3 tasks/_scripts/task_status.py --dir tasks/<PLAN> done N <sha7>` y marca `- [x]` los criterios cumplidos en el `.md` de la tarea.
- Bloqueo real: `... blocked N "<motivo>"`. No commitees el task-board.

## Pruebas (solo las de tu tarea, UN patrón por llamada, nunca la suite completa)
Desde la raíz del workspace, con `PLAN_WT=<PLAN>`:
- `task-board/tasks/_scripts/back-test.sh "<patrón jest>"` (tsc + jest de ese spec), `--e2e "<patrón>"`, `--cmd "<sh>"` (p. ej. `npm run migrate`, `npm run migration:revert`; corre en contenedor contra el Postgres local). Nunca `npm test`/`npx jest` sueltos ni `--targeted` salvo que la tarea lo pida.
- Migraciones: deben subir y bajar limpias; al terminar deja la BD local migrada hacia arriba.
- Todo con `timeout`; salidas resumidas (conteos), nunca el volcado. No repitas lo que ya corriste.

## Presupuesto
Objetivo ~20 llamadas, tope duro **30** y un solo commit. Agrupa comandos en una sola llamada (`cmd1 && cmd2`), escribe varios archivos de una vez, commit + estado + nota en una llamada. Al llegar al tope: commitea lo hecho, anota qué quedó y qué falta en `CONTRATOS.md` y reporta; otro agente continúa. Nunca esperes una corrida en segundo plano ni entregues un reporte "provisional". No lances agentes. No leas PDFs.

## Documentación
Si cambiaste comportamiento: reescribe el `docs/` del módulo (estado actual, sin IDs de tarjeta ni fechas; módulo nuevo = doc nuevo + fila en la tabla del `CLAUDE.md` del repo) y corre `python3 task-board/.claude/skills/kanban-orchestrator/scripts/check_docs_size.py`.

## Respuesta final (máx. 10 líneas, español)
Estado (READY_FOR_REVIEW / BLOCKED), sha7, pruebas con conteos, desviaciones del plan, y añade al final de `CONTRATOS.md` (tarea, commit, nombres reales: rutas, endpoints, exportaciones, claves i18n, migraciones; modelo, llamadas y tokens aproximados) lo que la siguiente tarea necesita.
