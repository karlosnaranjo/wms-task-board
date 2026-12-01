# Sprint

> Procedimiento del barrido para tarjetas en Sprint: worktrees, ejecución de tareas, pruebas dirigidas, QA y cierre. Parte del skill `kanban-orchestrator` (índice y preparación en `../SKILL.md`). Para ejecutar una tarjeta se lee SOLO este archivo. Los casos poco frecuentes están en `sprint-extras.md`: tarea manual que bloquea (tag `bloqueo`), varias tarjetas en Sprint a la vez (fan-out) y Gate 2 (apagado).

### Sprint (config.columns.sprint)
Encontrar una tarjeta gestionada aquí significa: plan aprobado, tareas ya creadas, pero
**ejecución sin empezar y ramas sin crear todavía**. **Antes de empezar**: si hay más de una
tarjeta gestionada en Sprint este barrido, el fan-out por subagente de "Desarrollo en
paralelo" (en `sprint-extras.md`) es obligatorio — contar las tarjetas primero y decidir modo (hilo
principal vs. un `Agent` por tarjeta) antes de tocar la primera. Evaluar también, por cada
tarjeta, el guardrail de tiempo/costo (al final de `aprobacion-plan.md`) antes de tocar el paso 1. Lo que sigue
(pasos 1-8) describe el procedimiento para una tarjeta:
1. **Requisito previo**: este paso solo corre si `sprint_execution.flags.enabled` es
   `true` en `config.local.json` (apagado por defecto en este proyecto hasta que el usuario
   confirme explícitamente activarlo). Si está en `false`, **NO** uses estos scripts —
   crea la rama directamente en el checkout compartido de cada repo, como cualquier otro
   flujo git manual, y avisa en el reporte del barrido que el mecanismo de worktrees está
   desactivado.

   Con el flag activo, crear por cada repo afectado un **git worktree dedicado a esta
   tarjeta** — nunca la rama sobre el checkout compartido de cada repo de servicio — con:
   `bash .claude/skills/kanban-orchestrator/scripts/create_worktree.sh <repo>
   <ID-DEL-PLAN>-<slug> origin/<base>`, **siempre `<base>` = `main`**, nunca la rama de
   integración ni otra rama intermedia, salvo que el repo **no tenga `main`**. Esa excepción
   debe tratarse como transición explícita y documentada, nunca implícita — verificar con
   git cuál es la rama base real del repo y pasarla explícitamente como `<base>`, el script
   nunca la infiere por su cuenta. El script es idempotente (`status=created` la primera vez,
   `status=existing` si ya existía de un barrido anterior — nunca destruye un worktree con
   trabajo en curso; si la ruta existe pero no corresponde a la rama esperada, aborta con
   exit 5 para revisión manual). Con la línea `RESULT ...` que imprime (repo, ruta del
   worktree, rama, SHA corto de la base), comentar en la tarjeta (campo `message`) el
   resultado por repo.
2. Mover la tarjeta Sprint → En Desarrollo de inmediato (antes de tocar código) y poner
   `Status: in_progress` en el `.md` del plan (así el escaneo de aprobación de barridos
   futuros no lo vuelve a considerar).
3. Ejecutar —sin pausar a preguntar, **salvo el checkpoint dinámico del guardrail de
   tiempo/costo (arriba), que sí interrumpe este paso cada
   `sprint_budget.checkpoint_every_tasks` tareas si la proyección lo dispara**— todas las
   `KanbanChecklistItem` de la tarjeta **cuyo `Executor type` (campo del `.md` de la tarea)
   sea `claude`**, dentro del worktree creado en el paso 1, respetando `Depends on`/`Blocks`
   de cada tarea del plan.
   **Un `Agent` nuevo por TAREA — nunca un agente que haga varias tareas ni "agrupar" tareas
   contiguas**: un agente por tarea arranca con poco contexto y termina antes de que crezca;
   dos agentes con tres tareas cada uno acumulan cientos de miles de tokens de contexto releído.
   - **El hilo principal solo orquesta y nunca lee código de producto.** Por cada tarea, en
     este orden: (i) renombrar el checklist item → `"<título> — IN PROGRESS"` y marcar
     `Status: IN_PROGRESS` en su `.md` ANTES de lanzar el agente; (ii) invocar `Agent` con el
     `model` de `agent_model` (el hook `require_agent_model.py` rechaza otro valor o su
     omisión), el agente de dominio (`factory-back`/`factory-front`/`factory-taskboard`) y un prompt autosuficiente
     y corto: id del plan, número de tarea, ruta del worktree, criterios de aceptación y, si
     hacen falta, rutas **y rangos de líneas** de los archivos a tocar (sacados con `grep -n`,
     no copiando archivos), más la "Disciplina de lectura" del `SKILL.md`; (iii) con el
     resultado (commit `<sha7>`), renombrar → `"<título> — READY FOR REVIEW — commit <sha7> —
     100%"` (`percent: 100`, `is_done: true`) y actualizar el `.md` (`Status:
     READY_FOR_REVIEW`, `Completed at`, criterios marcados).
   - **Tope por agente: unas 30 llamadas a herramientas y un solo commit.** Si se acerca al
     tope sin terminar, commitea lo que lleve, anota el estado en `CONTRATOS.md` y devuelve
     qué falta; el hilo principal lanza un agente **nuevo** (no continúa el anterior) solo con
     lo pendiente. Un agente nunca espera una corrida en segundo plano ni entrega un reporte
     "provisional": termina la tarea o devuelve exactamente qué falta.
   - **Secuencial por defecto**: las tareas de un mismo worktree van una tras otra. Solo se
     lanzan en paralelo (máximo 2) tareas independientes de repos/worktrees distintos.
   - **Tareas con `Executor type` distinto de `claude`**: nunca las ejecutes; quedan `TODO`
     sin tocar su checklist item.
   - **Una tarea `claude` que depende (`Depends on`), directa o transitivamente, de una
     tarea no-`claude` sin terminar**: no se puede empezar todavía. Sáltala y sigue con
     cualquier otra tarea `claude` independiente. Si al final no queda ninguna tarea
     `claude` pendiente que se pueda avanzar (todas las que faltan están bloqueadas así),
     ir al apartado "Tareas manuales y tarjetas bloqueadas" de `sprint-extras.md` en vez del paso 4.
4. Cuando TODAS las tareas **`claude`** de la tarjeta terminan (las de otro `Executor type`
   no cuentan para este punto — quedan pendientes, ver el apartado de abajo), **antes de
   generar el documento de QA**, corre la **validación dirigida de pruebas** (ver "Validación
   dirigida de pruebas" más abajo — ya no la suite completa, DEC-005) y, si pasa (o queda
   resuelta dentro del límite de reintentos), la **auditoría automática de entrega** (Gate 2
   — ver `sprint-extras.md`; apagado por defecto), con el worktree todavía abierto.
5. **Push + cierre del worktree — inmediato, no espera a "En Desarrollo"**: en cuanto la
   validación dirigida de pruebas y la auditoría de entrega (Gate 2) terminan (con o sin tag
   `auditoria`, ver ese apartado), por cada repo afectado, **antes de correr
   `finish_worktree.sh`** (que borra el worktree) llamar `diff_impact` de graphify (ver
   "Contexto de relaciones entre código" arriba, si está disponible para este proyecto) con
   el worktree todavía abierto y comparar el resultado contra `## Puntos de impacto
   detectados` del plan (no descubrir desde cero — ya se anticipó al planear, esto solo
   verifica que el desarrollo la cubrió):
   - Punto de la lista marcado **Modificar** que el diff real no tocó, o punto marcado
     **Verificar** sin ninguna prueba nueva/existente que lo cubra → anotarlo en el comentario
     de cierre para que el desarrollador lo revise en "En Desarrollo" (no bloquea el push;
     ver punto anterior de esta lista: solo se avisa, no se escribe la prueba automáticamente).
   - Impacto real que `diff_impact` encuentra y que **no** estaba en la lista del plan →
     anotarlo igual, como discrepancia entre lo planeado y lo realmente tocado (puede ser un
     hallazgo del propio análisis del plan que quedó corto). Luego:
   `bash .claude/skills/kanban-orchestrator/scripts/finish_worktree.sh <repo>
   <ID-DEL-PLAN>-<slug>` — pushea la rama a origin (`git push -u origin
   feature/<ID-DEL-PLAN>-<slug>`, normal, nunca force) y borra el worktree en el mismo
   paso. **El checkout compartido del repo nunca se toca aquí ni en ningún otro momento de
   este flujo.** A partir de este punto la rama ya es definitiva en origin — el
   desarrollador puede probarla cuando quiera con su propio `git checkout` en el checkout
   compartido (necesario para probar de verdad si el stack de desarrollo monta los repos
   como volúmenes en vivo).
6. **Actualización de documentación del sistema**: actualizar los `docs/` de cada repo tocado
   (el doc del módulo o pieza afectada, reescribiendo el estado actual; nunca bitácora, IDs ni
   fechas) y, solo si apareció un módulo o doc nuevo, agregar su fila a la tabla del `CLAUDE.md`
   de ese repo. Correr `check_docs_size.py` y corregir lo que reporte. Se hace en la misma rama,
   commiteando y pusheando ese cambio también. El worktree de este paso ya se borró en el
   punto 5; si hace falta, usar el mismo camino de "reabrir sobre rama existente" de
   `create_worktree.sh` que describe la sección de hilos de error. Nunca cerrar un sprint que
   cambió comportamiento documentado sin reflejarlo en su doc.
7. **Si `qa_docs.flags.generate_qa_consultor` es `false` (estado actual de este proyecto): saltar este paso completo** —
   no redactar `QA_CONSULTOR.md`, no convertirlo a Excel ni adjuntar nada a la tarjeta; seguir al paso 8 (cierre de
   archivos: el plan pasa a `plan/completed/` con `Status: qa` sin documento de QA). Con el flag en `true` (o ausente):
   Redactar `qa/<ID-DEL-PLAN>-<slug>/QA_CONSULTOR.md` a partir de
   `qa/_templates/QA_CONSULTOR.md` (mismo formato de siempre: bloque de metadatos, intro "Qué
   cambia y por qué" con sus diagramas Mermaid si aplica, y "Pruebas paso a paso" numeradas).
   **Por cada ítem marcado Verificar en `## Puntos de impacto detectados` del plan**, agregar
   una prueba más — traducida a pantalla/proceso de negocio (nunca nombres técnicos), para que
   el consultor también valide esa zona aunque la tarjeta no la haya tocado directamente.

   **Bloque de metadatos** (`**Cliente:**`/`**Solicitado por:**`/`**Entorno de pruebas:**`/
   `**Fecha de inicio de pruebas:**`, ver comentario en la plantilla): si el origen es (A)
   requerimiento, llenar Cliente y Solicitado por con `client.name`/`requested_by` de
   `kanban_api.py requirement <id>` (datos ya leídos al escribir el plan, no hace falta
   volver a consultar la API solo para esto). Si el origen es (B) tarjeta manual con tag `ia`
   (sin requerimiento asociado), o esos campos vienen vacíos en el requerimiento, dejar la
   línea sin valor. Entorno de pruebas y Fecha de inicio de pruebas **siempre quedan vacías**
   acá — se deciden después (en qué entorno se prueba y cuándo arranca el consultor), no son
   dato del cierre de Sprint.

   Convertirlo a Excel editable (el consultor no puede escribir resultados sobre un PDF de
   solo lectura):
   `python3 .claude/skills/kanban-orchestrator/scripts/qa_md_to_xlsx.py
   qa/<ID-DEL-PLAN>-<slug>/QA_CONSULTOR.md` → genera
   `qa/<ID-DEL-PLAN>-<slug>/QA_CONSULTOR.xlsx` (mismo encabezado — banner + bloque de
   metadatos — en las 2 hojas; Hoja "Resumen": intro + diagramas Mermaid como imagen; Hoja
   "Pruebas": una fila por prueba, con dropdown OK/Falla/N/A en la columna Resultado y una
   fila-resumen de conteos — completamente editable, sin proteger). Requiere
   `openpyxl`/`Pillow`; si el host no las tiene (caso normal hoy), el script las corre en un
   contenedor Python descartable (`docker` en PATH) — nunca instala nada de forma permanente,
   aborta con instrucciones si falta algo.

   Adjuntar con **título fijo `QA Consultor`** (nunca variarlo con el título de la tarjeta ni
   con su id — es la clave que usa "Pruebas Erróneas" para localizarlo):
   `kanban_api.py attach <card> qa/<ID-DEL-PLAN>-<slug>/QA_CONSULTOR.xlsx "QA Consultor"`.
   El `.md` se queda en la carpeta como fuente versionada (no se adjunta a la tarjeta).

   Si `qa_docs.flags.qa_consultor_format` es `"pdf"` (rollback manual, sin rediseñar nada):
   usar el camino anterior — `plan_to_pdf.py` sobre el mismo `.md`, adjuntar el `.pdf` con el
   mismo título fijo.

   El documento QA Técnico está **apagado por defecto**
   (`qa_docs.flags.generate_technical_doc=false`); no generarlo ni adjuntarlo. El resultado
   del Gate 2 (cuando esté activo) queda registrado únicamente vía el tag `auditoria` y los
   comentarios `### AUDITORIA-PENDIENTE #<n>` (ver "Auditoría automática de entrega" abajo),
   no en un documento aparte. La
   tarjeta se queda en En Desarrollo — no la muevas más, incluso si quedó con tag `error` o
   `auditoria` por los pasos anteriores.
8. **Cierre del sprint en archivos**: con las tareas `claude` al 100% y el documento de QA
   Consultor generado y adjunto, mover el plan y todos sus acompañantes (`.md`, `.pdf`/`.xlsx`,
   anexos con el mismo prefijo `<ID-DEL-PLAN>-<slug>`) de `plan/` a **`plan/completed/`** y
   poner `Status: qa` en el `.md`. Esto ocurre aunque la tarjeta haya quedado con tag `error`
   — el seguimiento de hilos de error lee los comentarios de la tarjeta, no la carpeta
   `plan/`; si necesitas el plan como contexto para una corrección, búscalo en
   `plan/completed/`. Las tareas se quedan en `tasks/<ID-DEL-PLAN>-<slug>/` (no se mueven).

#### Validación dirigida de pruebas (antes del documento de QA — DEC-005)

**Cuándo y cómo (2026-11-13, medido en los logs de las colas: ~40 corridas de prueba por tarjeta, ~6 cortadas por el tope de 600 s del comando):** los agentes de tarea corren como máximo 2 veces los archivos de test de SU tarea (`<repo>-test.sh` ya no incluye `tsc` ni lint en el modo normal) y no repiten un comando idéntico sin cambios de código; el hilo principal corre UNA sola vez por repo, al terminar todas las tareas `claude` (las manuales no cuentan), `<repo>-test.sh --check` (typecheck + lint) y luego los archivos de prueba de la tarjeta, con `--detach` y `--wait <id>` (repetir mientras diga `STILL_RUNNING`). Un comando cortado por tiempo (exit 124/143, `TIMEOUT`, `BUSY`) nunca se relanza igual en primer plano. Los scripts toman un cupo de pruebas a nivel de máquina (2 cupos compartidos con los otros proyectos), así que `BUSY` significa «hay otras suites corriendo», no un fallo.

**Regla vigente (DEC-009): cada tarjeta corre SOLO sus propios archivos de prueba, sin arrastrar otros.** Lista = `git diff --name-only origin/main...HEAD` filtrando `*.spec.ts`/`*.test.ts(x)`; se corren con `tasks/_scripts/<repo>-test.sh "<patrones>"` (`PLAN_WT=<plan>`). **No usar `--mode targeted` ni `--changedSince`/`--changed`** (arrastran pruebas de dependientes ajenas y pasan del tope de 20 min); el bloque de abajo queda solo como referencia histórica. Un fallo en una prueba ajena no se persigue aquí: va a la tarjeta de mantenimiento.

**La suite completa ya no corre por tarjeta.** Corre una sola vez, antes de publicar
`develop`: en `/deploy-test` (Fase 2c, con el usuario presente para corregir) y en el camino
automático de "Por Probar" (ver esa sección). Aquí, por cada repo afectado por el plan, se
corren **solo las pruebas relacionadas con lo que cambió la tarjeta**, dentro de su worktree:

```
python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py run <repo> \
    --worktree <ruta-del-worktree> --mode targeted --base origin/main
```

- **Qué selecciona**: `jest --changedSince=origin/main` (back/app) o `vitest run --changed
  origin/main` (front) — los tests nuevos/cambiados y los que dependen (directa o
  transitivamente) de un archivo que la rama cambió. `web` no tiene suite automatizada; si
  un plan la toca, su validación sigue siendo manual (`npm run build` + revisión visual).
- El runner toma el **candado global** (nunca dos suites a la vez, de ningún repo —
  reemplaza la serialización manual entre tarjetas que compartían repo), chequea Postgres y
  memoria disponible antes de correr y tiene tiempo máximo (config `test_suite`).
  `status=env_error` o `timeout` **no es un pass**: dejar comentario simple en la tarjeta y
  en el reporte del barrido ("validación de pruebas pendiente por entorno: <motivo>") y
  seguir con el cierre — sin reintentar en bucle.
- `num_total_tests: 0` con un plan que pedía pruebas nuevas = faltan pruebas: es un criterio
  de aceptación incumplido de la tarea, no un "pass".

Por cada prueba fallida (se asume de la tarjeta: solo corrieron pruebas relacionadas con su
cambio):
- **Corregir** y re-correr primero solo las fallidas (`--only @<json del run>`), y al final
  la dirigida completa otra vez. Máximo **3 intentos por fallo**; si los agota → comentario
  raíz `### ERROR-SPRINT #<n>` (`<n>` contador local a la tarjeta, empezando en 1) con
  prompt autosuficiente (repo, archivo, comando exacto para reproducir, salida del error,
  hipótesis) + tag `error` (`config.tags.error`). No detiene el flujo: igual se genera y
  adjunta el documento de QA.
- **Si hay motivo concreto para creer que no lo causó la tarjeta**, comprobarlo:
  `suite_runner.py run <repo> --ref origin/main --mode full --only @<json del run>`. Si
  también falla en `main` → no es de la tarjeta: **no** crear hilo ni tag `error`; dejar un
  comentario en la tarjeta de mantenimiento (`test_suite.maintenance.card_id`) con repo,
  test, mensaje y la tarjeta que lo encontró — se corrige en la rama de mantenimiento
  durante el próximo `/deploy-test`.

**Retirado por DEC-005**: hilos nuevos `### ERROR-PREEXISTENTE` y `PREEXISTING_FAILURES.md`
como registro activo (queda como histórico de solo lectura). Los hilos
`### ERROR-PREEXISTENTE` que ya existen en tarjetas viejas se siguen procesando con el
mecanismo `Corregir`/`Corregido` de "Seguimiento de hilos de error", pero la corrección va a
la **rama de mantenimiento** (`test_suite.maintenance.branch`, creada desde `origin/main` si
no existe en ese repo; si existe, `git merge origin/main` primero), no a la rama de la
tarjeta — y se deja constancia en la tarjeta de mantenimiento, sin tocar más
`PREEXISTING_FAILURES.md`.
