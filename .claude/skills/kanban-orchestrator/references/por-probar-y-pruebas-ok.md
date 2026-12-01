# Por Probar y Pruebas OK

> Despliegue automático a pruebas de las tarjetas en Por Probar y cierre en Pruebas OK. Parte del skill `kanban-orchestrator`: índice y preparación en `../SKILL.md`. Las menciones a otras secciones "más abajo/arriba" están en el archivo hermano de `references/` que corresponda a esa columna.

### Por Probar (config.columns.por_probar)

**Paso 0 — preguntar antes de tocar nada (definido 2026-10-08, decisión del dueño del
producto — reemplaza el camino anterior "sin pedir confirmación").** Identificar primero,
solo leyendo (sin ejecutar `check_repo.sh`/`suite_runner.py`/scripts con efectos), las
tarjetas gestionadas en esta columna sin tag `release` que sí tienen rama asociada (paso 1
de abajo). Si no hay ninguna, no preguntar nada, seguir con la columna siguiente. **Antes de preguntar,
correr `python3 .claude/skills/deploy-test/scripts/deploy_config.py config`: si sale con error
(`deploy_pruebas` sin configurar), no preguntar ni desplegar; dejar las tarjetas donde están, avisar
en el reporte "despliegue a pruebas sin configurar" y seguir con la columna siguiente.** Si hay al
menos una, preguntar con `AskUserQuestion` una sola vez por el lote completo del barrido
(listando las tarjetas por título, nunca solo por id) si se corre el skill `deploy-test`
sobre ellas ahora:
- **Sí** → seguir con el resto de esta sección (pasos 1-7) para cada tarjeta del lote.
- **No** → no tocar ninguna tarjeta de este lote en este barrido; seguir con la columna
  siguiente sin dejar comentario ni tag.

Confirmado, el mecanismo es el mismo que el comando manual del skill `deploy-test` (mismos
scripts), con las mismas dos diferencias fijas por tratarse de un camino sin supervisión
paso a paso (una vez confirmado el lote, no se vuelve a preguntar tarjeta por tarjeta):
- **Siempre** modo "construir sobre la rama de integración actual" — nunca se recrea esa
  rama desde `main` aquí; no hay quien conteste esa pregunta a mitad del barrido.
- **Nunca** se reinsertan datos de prueba ni se toca la base del servidor de pruebas desde
  aquí — eso requiere siempre confirmación humana explícita aparte.

1. **Resolver tarjeta ↔ rama**: buscar en `plan/*.md` y `plan/completed/*.md` el archivo
   cuya línea `Kanban card: <id-de-esta-tarjeta>` coincida. Leer su línea `Branch:`
   (puede traer anotaciones entre paréntesis; tomar solo el primer token). Si no hay
   plan con esa tarjeta, o el plan no tiene línea `Branch:`, no actuar sobre esta tarjeta
   en este paso.
2. **Repos afectados**: por cada repo de `deploy_pruebas.deployable_repos`
   (`python3 .claude/skills/deploy-test/scripts/deploy_config.py repos` —
   skill hermano, armado por separado),
   `git ls-remote --heads origin <rama>`. Solo se tocan los repos donde exista.
3. **Base por repo**: `git fetch origin --prune --quiet`; `BASE_REF = origin/<develop_branch>`
   si existe ahí, si no `origin/main`.
4. **Validación sin efectos, TODOS los repos afectados primero**:
   `bash .claude/skills/deploy-test/scripts/check_repo.sh <ruta_repo> <BASE_REF>
   <rama>` por cada uno. Si **cualquiera** devuelve conflicto (exit 4) u otro error
   (sucio, rama/base inexistente): no tocar ningún repo de esta tarjeta, ir al paso 7.
   **Prohibido resolver conflictos a ciegas en este camino automático** — no hay humano
   que decida cómo combinar lógica de negocio en conflicto; aquí un conflicto es siempre
   un fallo, nunca un caso a resolver solo.
4b. **Suite completa sobre el candidato (DEC-005 — este camino también corre la suite, y
   si hay fallos nuevos de la tarjeta no publica)**. Por cada repo afectado con suite
   (back, front, app — `web` no tiene, se salta solo), en el orden de
   `deploy_pruebas.deployable_repos`:
   `python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py run <repo> --ref
   <BASE_REF> --merge <rama> --mode full --out <scratchpad>/suite-<card>-<repo>.json`
   (worktree propio del runner, candado global, chequeo de salud, tiempo máximo; nunca toca
   el checkout compartido).
   - `env_error`/`timeout` → **no publicar esta tarjeta en este barrido** y no moverla de
     columna (no es culpa de la tarjeta): anotar el motivo en el reporte del barrido; el
     próximo barrido lo reintenta solo.
   - Fallos → clasificarlos: `suite_runner.py attribute <repo> --failures <json>
     --base-ref <BASE_REF> --branches <rama>`.
     - **Bloquean** solo los veredictos `rama:<rama>` (la rama los causa) o `combinacion`
       (choca con lo que la rama de integración ya tiene) → ir al paso 7 sin publicar
       nada: comentario simple (qué pruebas fallan, qué pantalla/módulo cubren, y que se
       corrige corriendo `/deploy-test` con la opción "corregir ahora"), registro en
       `BLOCKED_TASKS.md` y mover a Pruebas Erróneas, igual que un conflicto.
     - **No bloquean** (`preexistente_main`, `intermitente`): no son de esta tarjeta —
       seguir al paso 5 y dejar un comentario en la tarjeta de mantenimiento
       (`test_suite.maintenance.card_id`) con repo, test y veredicto, salvo que ese mismo
       test ya figure en un comentario suyo posterior a la última corrección registrada
       ahí (no repetir).
   - Todo verde → paso 5.
5. **Publicar la rama de integración y sincronizar el servidor, repo por repo** (mismo
   orden en que aparecen en `deploy_pruebas.deployable_repos`), solo si los pasos 4 y 4b
   pasaron en todos:
   `bash .claude/skills/deploy-test/scripts/rebuild_develop.sh <ruta_repo> <BASE_REF>
   <rama>` → `bash .claude/skills/deploy-test/scripts/sync_server.sh <server_dir>`.
   Si un repo falla aquí
   (ej. `--force-with-lease` chocó porque alguien más publicó la rama de integración
   mientras tanto): detenerse ahí, no seguir con los repos siguientes de esta tarjeta — ir
   al paso 7, dejando explícito qué repos de esta tarjeta sí quedaron publicados/
   sincronizados y cuáles no (cada repo es independiente, igual que en el skill
   `deploy-test`).
6. **Cerrar en éxito**: si todos los repos tocados verifican SHA local == remoto ==
   servidor, comentar en la tarjeta (`comment-card`) un resumen simple (repos, rama, SHA
   nuevo de la rama de integración por repo), con la primera línea del comentario fija en el
   marcador `### DEPLOY-OK` — ancla que usa la corrección automática de defectos de QA en
   "Pruebas Erróneas" (ver esa sección) para saber desde dónde leer comentarios nuevos — y
   `tag-add <card> <config.tags.release>`. La tarjeta se
   queda en "Por Probar" — el barrido no la mueve de columna; las pruebas del equipo
   deciden si pasa a Pruebas OK o a Pruebas Erróneas. (Si `sprint_execution.flags.enabled`
   está en `true`, el worktree de esta tarjeta ya se había borrado mucho antes, al terminar
   el Sprint automático — ver paso 5 de esa sección. Este paso nunca toca worktrees, solo
   el checkout compartido del skill `deploy-test`, que es un checkout aparte del de
   desarrollo.)
7. **Fallo** (conflicto del paso 4, fallos nuevos de la tarjeta en la suite del paso 4b, o
   publicación/sync fallida del paso 5): registrar en `BLOCKED_TASKS.md` (repo(s), rama,
   qué falló, qué repos quedaron publicados si aplica), comentar en la tarjeta explicando
   el motivo en simple, y mover la tarjeta a Pruebas Erróneas
   (`config.columns.pruebas_erroneas`). No poner tag `release`.

**Tu responsabilidad en este camino automático llega hasta el servidor de pruebas
sincronizado**, siempre en modo "construir sobre la rama de integración actual". Nunca
reinsertes datos de prueba ni toques la base del servidor de pruebas desde el barrido — eso
sigue siendo exclusivamente manual, con confirmación humana.

### Pruebas OK (config.columns.pruebas_ok)
Marcar tareas DONE (en los `.md` de `tasks/` y en los checklist-items con `percent:100`) y
poner `Status: done` en el plan, que ya está en `plan/completed/` desde el cierre del sprint.
Si un plan de flujo antiguo sigue en `plan/`, moverlo ahora (con sus `.pdf`/`.xlsx` y anexos).
**Nunca mover la tarjeta a "Liberado" desde este paso** — se queda en "Pruebas OK". Esa
columna es exclusiva de una versión ya publicada (tag real sobre `main`) y solo el skill de
liberación de versión la mueve ahí (con confirmación y el título prefijado con la versión).
