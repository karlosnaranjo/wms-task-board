---
name: release-version
description: Libera una o varias ramas feature/fix DIRECTO a main en los repos liberables de Factory (back y front). Calcula una versión UNIFICADA (la misma X.Y.Z en back y front; pregunta interactivamente si es major/minor/fix), genera con IA un borrador de changelog NO técnico consolidado por módulo funcional — usando como materia prima las tarjetas Kanban de la columna "Pruebas OK" asociadas a las ramas — que el usuario aprueba antes de escribir nada, actualiza package.json y CHANGELOG.md y publica: commit release(<repo>): vX.Y.Z + tag anotado vX.Y.Z + push de main y del tag, repo a repo. Después mueve las tarjetas liberadas a la columna "Liberado" anteponiendo la versión al título (con confirmación). NO despliega a producción (eso es un paso aparte que este skill nunca hace). Soporta modo DRY-RUN (/release-version --dry-run, o si el usuario pide "simular la liberación"): ensaya todo el flujo — incluidos merges, versión, changelog y git push --dry-run contra origin — sin dejar nada definitivo, y limpia worktrees y tags locales al terminar. Invocación MANUAL únicamente (comando /release-version). Úsalo cuando el usuario pida "liberar versión", "sacar release", "publicar a main" o "simular la liberación".
---

# release-version — liberación de versiones a main

Une las ramas aprobadas directo a `main` en cada repo liberable (`back` y `front`),
deja la versión publicada (archivos de versión actualizados, `CHANGELOG.md`, commit de
release, **tag anotado `vX.Y.Z`**, push de main + tag) y cierra el ciclo moviendo las
tarjetas Kanban a "Liberado". **No toca ninguna rama de integración, no despliega a
servidores.**

## Flujo completo de una versión de Factory

1. **`/release-version <ramas>`** — merge a `main` de las ramas feature/fix en cada
   repo donde existan, **versión única** (misma `X.Y.Z` en back y front), changelog,
   commit `release(<repo>): vX.Y.Z` y **tag `vX.Y.Z`** por repo, push de main y tag,
   tarjetas a "Liberado".
2. **Desplegar a producción es un paso aparte** que este skill nunca hace: se hace
   después, a mano o con el proceso de despliegue del proyecto, desde el tag publicado.

**Formas de invocar este skill:**
- **`/release-version <rama...>`** — flujo completo: Fases 0 a 9.
- **`/release-version --dry-run <rama...>`** — **simulacro**: mismo flujo pero sin
  dejar NADA definitivo (ver sección "Modo dry-run"). También aplica si el usuario
  pide "simular la liberación", "en modo prueba", "dry run", etc.

## Configuración

Todo vive en `config.local.json` (raíz de este task-board), bloque `liberar_version`.
Forma mínima:

```json
"liberar_version": {
  "main_branch": "main",
  "tag_prefix": "v",
  "worktree_root": ".release-wt",
  "releasable_repos": {
    "back":  { "version_files": ["package.json"], "changelog": "CHANGELOG.md", "version_group": "factory" },
    "front": { "version_files": ["package.json"], "changelog": "CHANGELOG.md", "version_group": "factory" }
  },
  "excluded_repos": {},
  "kanban": { "pruebas_ok_column": "pruebas_ok", "liberado_column": "liberado", "title_prefix_template": "v{version} - " },
  "flags": { "require_confirmation": true, "unified_version": true }
}
```

Además se usan `admin_api`, `board_id` y `columns` del mismo archivo (Kanban).
`release_config.py` valida todo y falla diciendo qué falta.

## Modo dry-run (simulacro sin efectos definitivos)

Ensaya la liberación COMPLETA para comprobar que todo saldría bien, con la garantía
de que al terminar no queda nada definitivo: **cero push, cero tags remotos, cero
cambios en el Kanban, cero cambios en los checkouts**. Lo único que se toca es el
área efímera `.release-wt/` (o el nombre que `liberar_version.worktree_root` defina) y
tags locales — y ambos se limpian al final.

Diferencias respecto al flujo real, fase por fase:
- **Fases 0–4: idénticas.** Son interactivas o solo-lectura, y la construcción de
  worktrees/merges/volcados ya es inocua. El borrador de changelog se redacta y
  aprueba igual (así el simulacro valida también la redacción).
- **Fase 5:** la palabra de confirmación es **"simular"** (no "liberar") — deja
  claro en la conversación que nada se va a publicar.
- **Fase 6: idéntica** (apply + changelog + commit + tag, todo local en los
  worktrees). Es deliberado: así se validan de verdad los guards y el formato de los
  archivos.
- **Fase 7:** `bash <scripts>/publish_release.sh <worktree> <ver> <base_sha>
  --dry-run` — ejecuta todos los guards y chequeos reales (base intacta, tag remoto
  libre) y usa `git push --dry-run` (contacta origin y valida credenciales y
  fast-forward SIN mover ninguna ref). Reporta `status=dry-run-ok` por repo.
- **Fase 8:** sin sincronización de clones (no hay nada nuevo en origin). Solo el
  reporte, marcado claramente como **SIMULACRO**: tabla de qué se habría publicado
  (repo | ramas | versión | SHA | tag).
- **Fase 9:** `python3 <scripts>/kanban_release.py apply --dry-run <ver>
  <card_id...>` — solo lee el board y reporta qué tarjetas se renombrarían y
  moverían, sin ninguna escritura.
- **Cierre obligatorio:** `bash <scripts>/cleanup_release.sh` (worktrees) +
  `bash <scripts>/cleanup_release.sh --tags <ver>` (borra los tags locales v<ver>
  creados por el simulacro — solo si no existen en origin). Verificar y reportar
  que los repos quedaron exactamente como estaban.

Si el simulacro pasa completo, la liberación real puede correrse a continuación con
total confianza — los worktrees se reconstruyen desde cero, así que no importa que
el simulacro los haya borrado.

**Alcance**: exactamente los repos que la persona que llena `config.local.json` puso
en `liberar_version.releasable_repos` (en Factory, `back` y `front`). **El orden de
liberación es el orden en que esas claves aparecen en `releasable_repos`**
(`release_config.py` lo respeta tal cual): pon `back` antes que `front`. Repos que no
están en `releasable_repos` (ver `liberar_version.excluded_repos` para documentar por
qué se excluyeron a propósito) simplemente no participan.

**Principio central: jamás se toca el checkout del desarrollador.** Todo el trabajo
ocurre en worktrees git *detached* bajo `<raíz de servicios>/<worktree_root>/<repo>`
(los crea `check_release.sh`); la rama `main` local de cada clone nunca se mueve. La
publicación es en **dos tiempos**: primero TODOS los repos quedan preparados en local
(merge + versión + changelog + commit + tag), y solo después se pushea repo a repo.

Scripts del skill (en `scripts/`, relativos a este archivo):
- `release_config.py config|repos|wtroot` — configuración validada.
- `verify_branch_completeness.sh <rama...>` — auditoría de solo lectura: por cada
  rama, en TODOS los repos configurados, si `origin/<rama>` existe y si ya es
  ancestro de `origin/main`. Fuente de verdad de la Fase 1.2 y de la verificación
  final de la Fase 8; también sirve standalone para auditar si una tarjeta ya
  liberada quedó completa en todos sus repos.
- `check_release.sh <ruta_repo> <rama...>` — preflight + worktree con los merges
  reales (exit: 2 sucio, 3 ref inexistente, 4 conflicto, 7 main local adelantado,
  10 red). Modo `--readonly`: solo crea el worktree sobre `origin/main`, sin merges;
  se usa para el repo que participa en la versión unificada sin tener ramas propias
  que liberar (ver Fase 1.2).
- `version_tool.py current|bump|apply` — versión actual (archivos de origin/main y
  tags), incremento SemVer, escritura en el worktree.
- `changelog_tool.py insert` — inserción idempotente de la sección de la versión.
- `check_versions.py [--ref REF] [--worktrees]` — verifica que back y front lleven la
  MISMA versión (`RESULT status=ok|fail`); con `version_mode=per_repo` no compara
  (`RESULT status=ok mode=per_repo`).
- `release_settings.py show|delete-branches|version-mode` — ajustes `release.*` del
  perfil (`version_mode`, `delete_merged_branches`; ver `docs/perfil-de-proyecto.md`).
- `delete_merged_branches.sh [--dry-run] <rama...>` — borrado opcional en origin de
  ramas ya fusionadas (solo con `delete_merged_branches=true`; Fase 8).
- `prepare_release.sh <worktree> <ver>` — commit `release(<repo>): vX.Y.Z` + tag
  anotado, local, con add selectivo (nunca `-A`).
- `publish_release.sh <worktree> <ver> <base_sha> [--dry-run]` — push main + tag +
  verificación (con `--dry-run`: `git push --dry-run`, nada se mueve).
- `cleanup_release.sh [--status | --tags <ver>]` — saneamiento/limpieza de worktrees
  y de tags locales de simulacros.
- `kanban_release.py match|apply [--dry-run]` — tarjetas: cruce rama↔tarjeta y
  rename+move (o su vista previa).
- `.claude/skills/kanban-orchestrator/scripts/suite_runner.py` — Fase 2c: suite
  completa de verificación sobre el worktree de liberación ya armado por
  `check_release.sh`, con candado global y chequeo de salud. Nunca corre pruebas con
  `npm test`/`npx jest`/`npx vitest` directo en este skill.

## Fase 0 — Preparación (siempre)

1. `python3 <scripts>/release_config.py config` — si falla, detenerse y decirle al
   usuario qué falta en `config.local.json`.
2. Por cada repo liberable, probar la red ANTES de tocar nada:
   `git -C <ruta> ls-remote origin >/dev/null` (con `GIT_TERMINAL_PROMPT=0`).
3. Auto-saneamiento: `bash <scripts>/cleanup_release.sh --status`. Si hay worktrees
   o tags locales residuales de una corrida anterior: si corresponden a la MISMA
   versión que se va a liberar y tienen el commit de release preparado, ofrecer
   reanudar desde la Fase 7; en cualquier otro caso, limpiar (`cleanup_release.sh` y
   `git tag -d` de los tags locales sin remoto, tras mostrarlos al usuario).
4. Este proceso es **interactivo y manual**. Nunca ejecutarlo dentro del barrido del
   orquestador Kanban, en un `/loop`, ni sin un humano confirmando.

## Fase 1 — Qué se libera

1. Ramas desde los argumentos del comando o preguntar. Si son varias, confirmar el
   **orden de merge**.
2. Matriz rama×repo — **prescriptiva, no solo informativa**:
   `bash <scripts>/verify_branch_completeness.sh <rama...>`. Para cada rama, chequea
   en TODOS los repos configurados (no solo los que un plan diga que afectó) si
   `origin/<rama>` existe y si su tip ya es ancestro de `origin/main`. Mostrar la
   tabla resultante. Rama que no existe en ningún repo liberable → abortar (typo, o
   solo existe en un repo excluido a propósito de `releasable_repos`: explicarlo).
   Repos donde aparece con `ya_en_main=false` **participan obligatoriamente** y
   reciben el merge de esa rama en la Fase 2 — sin excepción, y sin importar lo que
   diga `Repos afectados` de ningún plan (ver "Reglas duras": ese campo es solo
   histórico, nunca autoridad sobre qué repos liberar).
   Repos donde la rama no existe: con `flags.unified_version=true` (el caso de
   Factory) **participan igual solo en la versión** — como back y front comparten
   número, un repo sin cambios propios recibe el bump, su sección de changelog, el
   commit de release y el tag, sin merges (worktree creado con `check_release.sh
   <ruta> --readonly`). Con `unified_version=false` simplemente no participan.
3. Tarjetas: `python3 <scripts>/kanban_release.py match <rama...>` (solo lectura).
   Mostrar tabla rama | repos | tarjeta (número, título, columna) o "sin tarjeta".
   - Tarjeta que NO está en la columna "Pruebas OK" → avisar (¿seguro que está lista?).
   - `pruebas_ok_sin_rama` no vacío → avisar: hay tarjetas probadas cuya rama no se
     está liberando (quizá se olvidó una). Informativo, no bloqueante.

## Fase 2 — Preflight y worktrees (sin efectos publicables)

1. Por cada repo afectado, en orden: `bash <scripts>/check_release.sh <ruta> <rama...>`
   (solo las ramas que existen en ese repo). Valida (tree limpio, refs, main local no
   adelantado), construye el worktree detached sobre `origin/main` con los **merges
   reales `--no-ff`** en orden, salta con aviso las ramas ya contenidas en main, y
   vuelca los **commits entrantes + diffstat por rama** — guardar esos volcados: son
   el insumo de la Fase 4.
2. Conflicto (exit 4) en algún repo → **Fase 2b** para ese repo antes de continuar.
3. Repos que participan solo en la versión (sin ramas): `bash <scripts>/check_release.sh
   <ruta> --readonly`. Guardar el `base_sha` que imprime.

## Fase 2b — Rama desactualizada / conflictos (solo con confirmación)

1. **Reporte simple ANTES de tocar nada**, por repo: qué archivos chocan y qué son en
   términos de negocio — no rutas crudas ni jerga git sin una frase que la explique.
2. Ofrecer las dos opciones y pedir confirmación explícita:
   - **(a) Poner la rama al día — recomendada:** en un worktree APARTE de la rama
     (nunca el checkout del desarrollador):
     `git worktree add --detach <tmp> origin/<rama>` → `git merge --no-edit
     origin/main` → resolver → commitear → `git push origin HEAD:refs/heads/<rama>`
     (push normal, **JAMÁS force**) → quitar ese worktree → reejecutar
     `check_release.sh` del repo: debe pasar limpio.
   - **(b) Resolver en el worktree de liberación:** rehacer el merge dentro de
     `.release-wt/<repo>` (`git merge --no-ff origin/<rama>`), resolver ahí y
     commitear el merge. Avisar: el mismo choque reaparecerá la próxima vez que se
     use esa rama.
3. Criterios: conservar la intención de ambos lados; **prohibido** `-X ours`/`-X
   theirs`. Si el conflicto toca lógica de negocio y la resolución no es obvia,
   detenerse y preguntar mostrando ambas versiones en términos simples.

## Fase 2c — Suite completa de verificación

El worktree de liberación (`.release-wt/<repo>`, Fase 2) ya tiene la combinación real de
todas las ramas que se van a liberar juntas — una combinación que puede no haberse
probado nunca junta. Por cada repo afectado con suite automatizada (`back`, `front`):

```
python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py run <repo> \
    --worktree <raíz-servicios>/.release-wt/<repo> --mode full
```

Solo para **verificar y preguntar**, nunca para corregir aquí — este worktree es
desechable y detached, no hay dónde pushear una corrección:
- Todo en verde → seguir a la Fase 3 sin preguntar nada más.
- `env_error`/`timeout` → mostrar el motivo y preguntar: reintentar tras corregir el
  entorno, liberar igual sin esta verificación (queda anotado en el reporte), o cancelar.
- Fallos → reporte simple (qué pantalla/módulo cubre cada prueba que falla) y
  `AskUserQuestion`: **liberar igual** (recomendado solo si el fallo es claramente
  ajeno — ej. ya se veía en `main` antes de esta liberación) o **cancelar** y corregir
  primero en la rama correspondiente antes de volver a intentar la liberación.

## Fase 3 — Versión unificada (pregunta interactiva #1)

1. Por repo participante: `python3 <scripts>/version_tool.py current <ruta>` —
   versión actual = max SemVer entre archivos de versión EN origin/main y tags v*
   locales/remotos. Mostrar tabla `repo | versión actual | fuente`.
2. **Versión unificada** (solo si `release_settings.py version-mode` da `unified`, el
   valor por omisión; con `per_repo` cada repo calcula su propia versión y bump).
   Con `flags.unified_version=true`, todos los repos de
   `releasable_repos` (grupo `factory`: back + front) llevan UNA sola versión `X.Y.Z`,
   siempre igual. Base = la MAYOR entre los participantes. (Con `unified_version=false`
   cada repo mantiene su propia versión.)
3. **Preguntar: ¿major, minor o fix?** con guía simple: *fix* = solo correcciones;
   *minor* = funcionalidad nueva compatible; *major* = cambio grande o incompatible.
4. `version_tool.py bump <base> <tipo>` → versión objetivo `X.Y.Z` (tag `vX.Y.Z`).
5. Guards, por participante:
   - La objetivo debe ser estrictamente mayor que su versión actual.
   - Tag `vX.Y.Z` en origin: si su commit es ancestro de origin/main y el mensaje del
     commit es `release(<repo>): vX.Y.Z` → ese repo **ya fue liberado en esta
     versión** (corrida anterior): marcarlo "ya liberado" y saltarlo en Fases 6–7.
     Cualquier otro caso → detenerse: revisión humana, no adivinar.
   - Tag `vX.Y.Z` SOLO local → residuo de una corrida que murió antes de publicar:
     mostrarlo y borrarlo (`git tag -d`).
6. Mostrar el salto por repo (ej. `back 1.4.2 → 1.5.0`) y, si algún archivo de versión
   va rezagado respecto a su tag, avisar que esta liberación lo resincroniza.

## Fase 4 — Borrador de changelog (pregunta interactiva #2)

El changelog es **para el usuario final del sistema**: español, sin jerga técnica
(nada de rutas de código, nombres de clases, jerga git). Trabajo del agente:

1. **Materia prima por rama**: la tarjeta Kanban del `match` de la Fase 1 (`title`,
   `description`, `solution`; si hace falta más contexto, el plan en
   `plan/completed/<ID>-<slug>.md`). Ramas sin tarjeta: los volcados de la Fase 2
   (commits + diffstat), y si los mensajes son opacos, leer el diff relevante
   (`git show origin/main...origin/<rama> -- <ruta>`).
2. **Consolidar por módulo funcional**: N commits/tarjetas del mismo tema = UN solo
   ítem; los detalles menores se funden en la descripción. Pocos ítems bien escritos,
   no un listado kilométrico.
3. Redactar cada ítem con este formato:
   ```markdown
   ### <Título del cambio en lenguaje de negocio>
   - **Tipo:** feat|fix|perf|refactor|docs|chore|breaking

   <Qué le pasaba al usuario / qué puede hacer ahora, en español simple.>
   ```
4. **Asignación ítem→repos**: los ítems que provienen de cambios en repos que
   comparten una misma pantalla o flujo de usuario (back y su front) se escriben en el
   CHANGELOG de ambos; los internos de un solo repo van solo al suyo. Un repo que
   participa solo en la versión y no tiene ítems propios recibe un ítem `chore`
   "Sincronización de versión con <el otro repo>".
5. Presentar el borrador COMPLETO en la conversación + tabla ítem | tipo | repos |
   tarjeta. **Iterar con el usuario hasta aprobación explícita.** Nada se escribe a
   disco en esta fase; tras aprobar, guardar los fragmentos `changelog-<repo>.md`
   (uno por repo, solo con sus ítems) en el scratchpad.

## Fase 5 — Confirmación destructiva única

Resumen consolidado: repos participantes (y "ya liberados" si los hay), ramas y
orden, versión `vX.Y.Z` con el salto por repo, ítems del changelog aprobados, total
de commits que entran a `main` por repo, tarjetas que se moverán a "Liberado".
Pedir la palabra **"liberar"** (en modo dry-run: **"simular"**). Sin ella, no
ejecutar nada de las Fases 6–7.

## Fase 6 — Preparación local (sin push)

Por repo participante, en el orden dado por `release_config.py repos` (el orden de
`releasable_repos` en `config.local.json`), saltando los "ya liberados" de la Fase 3:

1. `python3 <scripts>/version_tool.py apply <worktree> <X.Y.Z>`
2. `python3 <scripts>/changelog_tool.py insert <worktree> --version <X.Y.Z>
   --date <hoy YYYY-MM-DD> --items <scratchpad>/changelog-<repo>.md`

**Antes de comitear nada (después de aplicar versiones y changelog en TODOS los
worktrees):** `python3 <scripts>/check_versions.py --worktrees`. Debe terminar en
`RESULT status=ok` (back y front con la MISMA versión). Si falla, **detenerse** y
corregir antes de preparar ningún commit — nada está publicado todavía.

3. `bash <scripts>/prepare_release.sh <worktree> <X.Y.Z>` — commit + tag local.

Si un repo falla: detenerse (no seguir con los siguientes). **Nada está publicado.**
Corregir la causa y reejecutar la Fase 6 solo de ese repo (los scripts son
idempotentes / reconstruibles); los repos ya preparados no se rehacen.

## Fase 7 — Publicación

Solo cuando TODOS los participantes están `status=prepared`. Por repo, mismo orden:

```
bash <scripts>/publish_release.sh <worktree> <X.Y.Z> <base_sha de check_release>
```

- **Push rechazado / base movida (exit 7)** — alguien pushó main entre medias. UN
  solo reintento automático: mostrar qué commits entraron, `git tag -d vX.Y.Z` en
  ese repo, reejecutar `check_release.sh` (reconstruye el worktree sobre el nuevo
  origin/main), repetir la Fase 6 de ese repo (mismos fragmentos de changelog ya
  aprobados) y volver a publicar. Si vuelve a fallar → **abortar y reportar**: hay
  actividad concurrente sobre main y eso se coordina entre humanos. JAMÁS `--force`.
- **Fallo a mitad** (unos repos publicados, otros no) → estado **partial**: tabla
  liberado / preparado-sin-publicar / fallido, causa exacta, e instrucción única:
  corregir y reejecutar el skill con la MISMA versión — la reanudación idempotente
  (Fase 3, guard del tag) salta los ya liberados y completa el resto.

## Fase 8 — Verificación, sincronización y reporte

1. Por repo: `git ls-remote origin refs/heads/main` == SHA del commit de release, y
   el tag `vX.Y.Z` presente en origin. Discrepancia = FALLO, detallarla. Además:
   `python3 <scripts>/check_versions.py --ref origin/main` debe dar `status=ok`.
2. **Completitud por rama**: re-correr `bash <scripts>/verify_branch_completeness.sh
   <rama...>` sobre las mismas ramas liberadas. Todas las filas deben quedar
   `ya_en_main=true`. Si alguna sigue en `false` (p. ej. alguien pusheó commits
   nuevos a esa rama durante la ventana de la liberación) → NO declarar éxito:
   reportarlo como **liberación incompleta** con la fila exacta (rama, repo,
   commits pendientes) y qué falta repetir.
3. Cortesía con los clones locales: donde el checkout esté en `main` y limpio,
   `git fetch origin && git merge --ff-only origin/main`; en el resto solo
   `git fetch` (+ `git branch -f main origin/main` si `main` no es la rama actual).
4. `bash <scripts>/cleanup_release.sh` — eliminar los worktrees (también si algo
   falló y se decide no continuar).
5. **Borrado de ramas fusionadas (opcional).** Si
   `python3 <scripts>/release_settings.py delete-branches` imprime `true`, proponer
   borrar las ramas liberadas (mostrar antes `delete_merged_branches.sh --dry-run
   <rama...>`) y, solo con confirmación, correr `bash <scripts>/delete_merged_branches.sh
   <rama...>`. Con `false` (omisión) no se pregunta ni se borra nada. Incluir
   `BRANCH_DELETED`/`BRANCH_KEPT` en el reporte.
6. Reporte (tabla): repo | ramas mergeadas | versión anterior → nueva | SHA main
   viejo → nuevo | tag | estado. Cerrar recordando que **desplegar a producción es un
   paso aparte**, nunca de este skill.

## Fase 9 — Kanban (con confirmación)

1. Con los `card_id` del `match` de la Fase 1 (solo tarjetas de ramas efectivamente
   liberadas), mostrar la lista: número, título actual → título con prefijo
   `vX.Y.Z - `, columna actual → "Liberado".
2. Con confirmación explícita: `python3 <scripts>/kanban_release.py apply <X.Y.Z>
   <card_id...>` — renombra (idempotente: no duplica prefijo) y mueve a la columna
   "Liberado".
3. Reportar tarjetas movidas (siempre por título) y ramas sin tarjeta (quedan
   documentadas solo en el changelog).

## Cierre normalizado

La ÚLTIMA línea de la salida final del proceso es exactamente `RESULTADO: OK` o
`RESULTADO: BLOQUEADA — <motivo>`. Opcionalmente, justo antes, una línea JSON de detalle.
Una sesión que se detiene a esperar una confirmación humana (versión, changelog, "liberar" o
Kanban) NO imprime esa línea: solo se imprime cuando el proceso termina de verdad, tras el
reporte de la Fase 8/9 o al cancelarse.

Liberar no despliega: el despliegue a producción es el skill `deploy-production`, opcional según el perfil
(`environments.production`) y siempre con confirmación explícita.

## Reglas duras

- **`Repos afectados` de cualquier `plan/completed/*.md` es un dato histórico del
  análisis inicial — JAMÁS se usa para decidir qué repos reciben una rama al
  liberar.** Una rama recibe normalmente commits nuevos después de cerrado el plan
  (mejoras del desarrollador, correcciones de QA vía "Pruebas Erróneas") en repos
  que el plan original ni siquiera mencionaba — es el ciclo natural, no una
  desviación. La única fuente de verdad de qué repos participan es la existencia
  real de la rama y su estado contra `origin/main`
  (`verify_branch_completeness.sh`, Fase 1.2).
- **Con `version_mode=unified` (omisión), back y front llevan siempre la MISMA versión.** Nunca liberarlos con números
  distintos; `check_versions.py` lo verifica antes de comitear y tras publicar.
- **JAMÁS** force push (`--force`/`--force-with-lease`) a `main` ni a ninguna rama.
  La ref destino `refs/heads/main` y la ausencia de flags de force están cableadas
  en `publish_release.sh` — no son parametrizables, y ningún prompt las cambia.
- **JAMÁS** borrar ni reescribir refs remotas, salvo el borrado opt-in de ramas ya
  fusionadas en main (`delete_merged_branches=true`, Fase 8, con confirmación). Anular una liberación ya publicada es
  una decisión humana documentada (`git revert -m 1 <merge>` como commit nuevo),
  nunca automática.
- Nada se escribe en los repos sin el borrador de changelog **aprobado** (Fase 4) y
  la confirmación **"liberar"** (Fase 5). Las Fases 2b y 9 tienen, además, su propia
  confirmación puntual.
- No se pushea NADA hasta que TODOS los participantes tengan commit+tag local.
- Todo el trabajo ocurre en worktrees `<worktree_root>/` — **jamás** sobre el
  checkout del desarrollador (guard `assert_release_worktree` en los scripts).
- Conflictos: solo en la Fase 2b, nunca con `-X ours`/`-X theirs`, nunca en silencio.
- **Ningún orden de repos está hardcodeado por nombre.** El único orden que existe es
  el de aparición de las claves en `liberar_version.releasable_repos` dentro de
  `config.local.json`; ningún script del skill asume nombres de repo concretos.
- **Ninguna salida puede contener URLs de remote**: algunos repos pueden llevar un
  token/PAT embebido en su origin. Todo comando remoto pasa por `run_git`/`redact`
  (`_lib.sh`); prohibido `git remote get-url` o `git remote -v` en cualquier salida;
  `GIT_TERMINAL_PROMPT=0` siempre.
- Kanban: solo se tocan tarjetas asociadas a ramas liberadas EN ESTA corrida, solo
  tras push verificado y con confirmación explícita.
- **Este skill nunca despliega a producción.** Liberar = main + tag + tarjetas.
- **Dry-run = cero efectos definitivos.** En modo simulacro está prohibido cualquier
  push real, cualquier escritura al Kanban y cualquier commit fuera de los worktrees;
  el cierre SIEMPRE incluye la limpieza de worktrees y de los tags locales creados
  (`cleanup_release.sh` + `cleanup_release.sh --tags <ver>`).
- Invocación manual e interactiva únicamente; nunca dentro de loops u orquestadores.
