---
name: deploy-test
description: Despliega una o varias ramas feature al entorno de pruebas QA en cada repo afectado (los repos activos son los que estén listados en `deploy_pruebas.deployable_repos` de config.local.json — en Factory, `back` y `front`). Si `develop` ya existe publicado, pregunta explícitamente si (a) recrearlo desde origin/main + merge de las ramas (descarta lo que develop tuviera de más) o (b) construir sobre el develop actual sin recrearlo, mergeando las ramas encima (no se pierde nada de lo ya publicado) — Fase 1b. Con la base elegida, hace push --force-with-lease y sincroniza la carpeta remota configurada (`deploy_pruebas.server.remote_path`) en el servidor de pruebas vía SSH. Si la rama a desplegar quedó desactualizada respecto a origin/main, puede ponerla al día — SIEMPRE contra origin/main, nunca mergeando develop ni otra rama feature dentro de la rama de la tarjeta — y resolver conflictos; los choques con otras ramas de la corrida se resuelven solo al construir develop. Siempre con un reporte simple y confirmación previa del usuario (Fase 2b). Antes de publicar corre la SUITE COMPLETA de pruebas sobre el candidato (Fase 2c, DEC-005 — es el único lugar del flujo donde corre completa antes de QA), clasifica cada fallo (de una tarjeta, preexistente, choque entre tarjetas, intermitente) y pregunta si corregir ahora, publicar igual o cancelar; los preexistentes y choques se corrigen en la rama de la tarjeta permanente "Mantenimiento de pruebas" (`fix/mantenimiento-pruebas`), que además entra sola a la corrida cuando tiene commits nuevos. Tras sincronizar el servidor, actualiza automáticamente (sin preguntar) la tarjeta Kanban asociada a cada rama si estaba en "En Desarrollo" ya terminada — la mueve a "Por Probar" y le pone tag Release (Fase 4b). Requiere el bloque `deploy_pruebas` de config.local.json configurado; si no lo está, se niega con un mensaje claro (esto lo cubre la tarjeta FAC-13). Invocación MANUAL únicamente (comando /deploy-test) — nunca parte del barrido del kanban-orchestrator. Úsalo cuando el usuario pida "desplegar a pruebas", "subir rama(s) a QA", "recrear develop" o "construir sobre el develop actual".
---

# deploy-test — despliegue manual de ramas al entorno de pruebas

Publica la rama de integración del perfil (`develop` por omisión; la calculan los scripts con
`project_stages.py integration-branch`) con la(s) rama(s) a probar mergeadas encima, y deja la carpeta remota
configurada (`deploy_pruebas.server.remote_path`) en el servidor de pruebas alineada con
`develop` (los repos marcados `runtime_source: true` en
`deploy_pruebas.deployable_repos` son los que el entorno de pruebas consume por clon de
`develop`; los demás componentes, si los hay, se entregan por otra vía). **No toca `main`
ni el runtime de producción.**

**Fuente de configuración: el perfil de proyecto (`environments.test` con `ssh` y `deployable_repos`,
ver `docs/perfil-de-proyecto.md`) tiene prioridad sobre `deploy_pruebas`. Si el perfil declara
`environments.test: null` y no hay `deploy_pruebas`, `deploy_config.py` y los scripts salen con exit 3
(«omitido»): omite el paso e informa, sin tratarlo como error. Exit 4 de `sync_server.sh` = comprobaciones
(`checks`) fallidas tras sincronizar.**

**Requisito (si la fuente es `config.local.json`): debe tener `deploy_pruebas` completo — al menos `server`
(host/user/clave/ruta remota reales) y `deployable_repos` (uno o más repos de servicio
reales, hermanos de este repo) — antes de poder ejecutarse. Mientras falte el bloque, o
sus valores sigan en reemplazo (como `/opt/REEMPLAZAR` o `PEGAR_...` de
`config.example.json`), el skill se NIEGA a continuar con este mensaje:
"deploy_pruebas sin configurar: define servidor, remote_path y deployable_repos; ver
config.example.json; esto lo cubre la tarjeta FAC-13". No intentes SSH, git push ni
ningún otro paso: mostrar el mensaje y terminar. Los demás skills (por ejemplo la
sección "Por Probar" del orquestador) deben tratar ese fallo como "despliegue a pruebas
no disponible todavía", no como un error del flujo.**

**`develop` tiene dos posibles bases, y el skill SIEMPRE pregunta cuál usar cuando ya
existe publicado (Fase 1b) — nunca asume:**
- **Recrear desde `origin/main`** (comportamiento histórico): `develop = origin/main +
  merge de la(s) rama(s) a probar`. Descarta cualquier otra cosa que develop tuviera
  publicada de una corrida anterior y que no forme parte de esta.
- **Construir sobre el `develop` actual**: `develop` se queda tal cual está y solo se
  le agrega encima, con merge, la(s) rama(s) nuevas de esta corrida. No se pierde nada
  de lo ya publicado.

Si `develop` **no existe todavía** en ningún repo afectado, no hay nada que preguntar:
se crea por primera vez desde `origin/main` en todos, como siempre.

Invocación: **`/deploy-test <rama...>`** — el flujo completo, Fases 0 a 5, con la
Fase 1b decidiendo la base de `develop` cuando aplica.

Alcance: todos los repos listados en `deploy_pruebas.deployable_repos` de
config.local.json (en Factory, `back` y `front`, hermanos de `task-board`, rama `main`) —
cualquier cantidad, iterando el dict tal cual, nunca un array fijo de nombres. Un repo
que no participe de este flujo simplemente no se agrega a `deployable_repos`; si conviene
dejar constancia explícita de por qué se excluyó, se documenta en
`deploy_pruebas.excluded_repos`.


Scripts del skill (en `scripts/`, relativos a este archivo). **Todos** salen con código
distinto de 0 y un mensaje claro en stderr cuando falta o es inválida la configuración
`deploy_pruebas` — nunca con traceback:
- `deploy_config.py config|repos|server` — configuración validada.
- `check_repo.sh <ruta_repo> <base_ref> <rama...>` — validación previa sin efectos
  (exit: 2 sucio, 3 rama/base inexistente, 4 conflicto). `base_ref` es `origin/main`
  (recrear) u `origin/develop` (construir sobre el actual), decidido en la Fase 1b.
- `rebuild_develop.sh <ruta_repo> <base_ref> <rama...>` — (re)construcción + push de
  la rama de integración del perfil (`develop` por omisión) desde `base_ref`.
- `.claude/skills/kanban-orchestrator/scripts/suite_runner.py` — **toda** corrida de
  pruebas del flujo (DEC-005): `run <repo> --ref <base> --merge <rama...> --mode full`
  arma el develop candidato en el worktree propio del runner (`.dev-wt/.suite/<repo>`,
  nunca en el checkout compartido) y corre la suite completa con candado global, chequeo
  de salud (Postgres + memoria) y tiempo máximo; `attribute` clasifica los fallos
  re-corriéndolos en `main` y en cada rama. Ver su `--help`. Lo usan también el
  kanban-orchestrator (pruebas dirigidas por tarjeta y camino automático "Por Probar").
- `sync_server.sh <server_dir>` — sincroniza `<remote_path>/<server_dir>` en el servidor.

## Fase 0 — Preparación (siempre)

1. `python3 <scripts>/deploy_config.py config` — si falla (sale con código distinto de 0
   y un mensaje `ERROR: ...` en stderr), **detenerse** y mostrarle al usuario ese mensaje
   tal cual, sin intentar seguir ni "adivinar" valores. Mientras `deploy_pruebas` no esté
   configurado el mensaje es: `deploy_pruebas sin configurar: define servidor,
   remote_path y deployable_repos; ver config.example.json; esto lo cubre la tarjeta
   FAC-13`.
2. Probar SSH **antes** de tocar nada local (si el servidor no responde no tiene
   sentido reescribir develop):
   `ssh -o BatchMode=yes -o ConnectTimeout=10 -i <ssh_key> <user>@<host> 'echo ok'`
   (host/user/clave: `deploy_config.py server`).
3. Este proceso es **interactivo y manual**. Nunca ejecutarlo dentro del barrido del
   `kanban-orchestrator`, en un `/loop`, ni sin un humano confirmando.

## Fase 1 — Preguntar qué desplegar

1. Preguntar al usuario la(s) rama(s) a desplegar (ej. `feature/CARD-123-slug`). Si
   son varias, confirmar el **orden de merge** (se aplican en ese orden sobre la base
   de `develop` que se elija en la Fase 1b).
2. Por cada repo de `deploy_config.py repos`: `git ls-remote --heads origin <rama>`
   para detectar dónde existe cada rama. Construir y mostrar la **matriz rama×repo**.
3. Si una rama no existe en ningún repo desplegable → abortar (probable typo; si solo
   existe en un repo fuera de `deployable_repos`, explicar que está excluido de este
   flujo y por qué, si `excluded_repos` lo documenta).
4. Los repos donde no exista ninguna de las ramas **no se tocan**.
5. **Rama de mantenimiento de pruebas (DEC-005, automático, sin preguntar)**: por cada
   repo afectado, si existe `origin/<test_suite.maintenance.branch>` (por defecto
   `fix/mantenimiento-pruebas`) y tiene commits que la base elegida en la Fase 1b no tiene
   (`git rev-list --count <BASE_REF>..origin/fix/mantenimiento-pruebas` > 0), agregarla a
   la lista de ramas de esta corrida **en primer lugar** (antes de las ramas de tarjetas:
   trae las correcciones de pruebas preexistentes sobre las que las demás se apoyan).
   Mostrarla en la matriz marcada "(mantenimiento de pruebas — automática)". Sin ella, las
   correcciones de preexistentes nunca llegarían a pruebas.

## Fase 1b — Elegir base de develop (solo si `develop` ya existe)

1. Por cada repo afectado, tras el `git fetch origin --prune --quiet` (ligero, se
   repite sin problema en la Fase 2): `git rev-parse --verify --quiet origin/develop`.
2. **Si `origin/develop` no existe en ningún repo afectado** → no hay nada que decidir:
   se crea por primera vez desde `origin/main` en todos, como siempre. Continuar
   directo a la Fase 2 sin preguntar nada de esto.
3. **Si existe en al menos un repo afectado** → por cada uno de esos repos, mostrar
   `git log --oneline origin/main..origin/develop` (lo que `develop` tiene hoy encima
   de `main`) para que el usuario entienda qué hay en juego antes de decidir. Luego
   preguntar explícitamente, con **una sola elección para toda la corrida** (aplica por
   igual a todos los repos afectados, igual que las ramas y su orden):
   - **(a) Recrear develop desde main — comportamiento histórico:** `develop` pasa a
     ser `origin/main` + la(s) rama(s) de esta corrida. Se descarta cualquier otra cosa
     que `develop` tuviera publicada de corridas anteriores y que no forme parte de
     esta lista (recuperable desde sus ramas feature y del backup local de la Fase 3).
   - **(b) Construir sobre el develop actual:** `develop` se queda tal cual está y solo
     se le agrega encima, con merge, la(s) rama(s) nuevas de esta corrida. No se pierde
     nada de lo que ya estaba publicado.
4. Fijar `BASE_REF` por repo según la elección: (a) → `origin/main` siempre; (b) →
   `origin/develop` en los repos donde exista, y `origin/main` en los que no (no hay
   "develop actual" que conservar ahí) — **avisar explícitamente** cuál caso aplica a
   cada repo antes de seguir, para que quede claro que ese repo puntual sigue creándose
   desde main aunque el resto se construya sobre develop.
5. `BASE_REF` (por repo) se usa en las Fases 2, 2b y 3 de esta corrida.

## Fase 2 — Validación y confirmación destructiva

1. Por cada repo afectado: `bash <scripts>/check_repo.sh <ruta_repo> <BASE_REF> <rama...>`
   con el `BASE_REF` fijado en la Fase 1b. El script verifica working tree limpio,
   existencia de rama(s)/base, y hace un **merge de ensayo** en un worktree temporal
   desechable (simula el develop nuevo: `BASE_REF` + merge de las ramas; ni `main` ni
   el `develop` real se modifican). Si `BASE_REF` es `origin/main`, además lista los
   commits de `origin/develop` que se perderían; si es `origin/develop`, confirma que
   no se pierde nada (modo aditivo). Si reporta **conflicto** (exit 4) en algún repo,
   NO abortar: pasar por la **Fase 2b** para ese/esos repos antes de continuar.
2. Presentar al usuario el resumen consolidado: repos afectados, ramas y orden, base
   usada por repo (recreada desde main / construida sobre develop actual), y — solo
   para los repos en modo "recrear" — los commits que se descartarán de
   `origin/develop` (con la nota de que son recuperables desde sus ramas feature y de
   que queda backup local).
3. Pedir **confirmación explícita** (ej. que responda "desplegar"). Sin confirmación,
   no ejecutar nada de las fases 2b–4.

## Fase 2b — Rama desactualizada / conflictos (solo con confirmación)

Cuando el merge de ensayo choca hay dos causas posibles, y se tratan distinto:

- **La rama quedó desactualizada respecto a `origin/main`** (se creó desde una versión
  anterior y `main` avanzó desde ese momento). Se puede poner al día — pero **siempre contra
  `origin/main`**, aunque `BASE_REF` de este repo sea `origin/develop`.
- **La rama choca con otra rama de esta corrida, o con lo que `develop` ya tiene
  publicado.** Ese choque se resuelve **únicamente al construir `develop`** (opción b).
  La rama no se toca.

Para distinguirlas: `git merge-tree --write-tree origin/main origin/<rama>` (sin efectos).
Si falla, la rama choca con `main` y aplica la opción (a); si pasa limpio, el choque es
con otra rama o con `develop` y aplica la (b) obligatoriamente.

**Regla dura: jamás mergear `origin/develop` — ni ninguna otra rama `feature/...` —
dentro de la rama de una tarjeta.** `develop` es la suma de muchas tarjetas; si entra en
una rama, esa rama arrastra el trabajo de todas las demás y la tarjeta deja de poder
liberarse sola con `/release-version`. Esto no es una hipótesis: un "poner al día"
contra `origin/develop` (en vez de `origin/main`) deja la rama de la tarjeta cargando
decenas de commits ajenos, y repararla después implica rama nueva desde `origin/main` +
`cherry-pick` de sus commits propios — mucho más costoso que evitarlo de entrada. Por
eso la regla es absoluta y no depende de que "total, ya se va a mergear todo junto".

El proceso PUEDE poner la rama al día contra `main` y resolver los conflictos, pero
únicamente después de explicárselo al usuario en simple y de que él confirme.

1. **Reporte simple ANTES de tocar nada.** En lenguaje no técnico, por repo: la rama se
   creó cuando el sistema estaba en una versión anterior y la base contra la que se va a
   publicar (la versión principal, o el develop ya publicado) cambió desde ese momento;
   ambos lados tocaron los mismos archivos y hay que decidir cómo combinarlos. Decir qué
   archivos chocan y qué son en términos de negocio (ej. "documentación interna del
   proyecto", "configuración de los servicios", "una pantalla concreta del sistema") —
   no rutas crudas ni jerga git sin una frase que la explique.
2. **Ofrecer las dos opciones y pedir confirmación explícita** (sin respuesta clara,
   no hacer nada):
   - **(a) Poner la rama al día contra `main` — solo si el choque es con `origin/main`:**
     traer los cambios de `origin/main` (nunca de `origin/develop`, aunque `BASE_REF`
     sea `origin/develop`) a la rama, resolver ahí los choques y publicar la rama
     actualizada. Queda lista para este y futuros despliegues y sigue pudiendo
     liberarse sola. Avisar: la rama cambia en GitHub (o el remoto que use el proyecto),
     quien trabaje en ella deberá actualizarse (`git pull`) después.
   - **(b) Resolver solo en `develop` — obligatoria si el choque es con otra rama de la
     corrida o con lo que `develop` ya tiene publicado:** la rama no se toca; los
     choques se resuelven al construir `develop`. Avisar: el mismo choque reaparecerá
     en el próximo despliegue de esa rama — es el costo aceptado de que cada tarjeta
     siga siendo liberable por separado.
3. **Opción (a), por repo afectado:** working tree limpio → `git fetch origin` →
   `git checkout -B <rama> origin/<rama>` → `git merge --no-edit origin/main` (SIEMPRE
   `origin/main`; jamás `$BASE_REF` cuando este sea `origin/develop`) → resolver los
   conflictos → commitear el merge → `git push origin <rama>` (push normal, NUNCA
   force) → volver a la rama en que estaba el checkout. Reejecutar `check_repo.sh` del
   repo: si pasa limpio, seguir a Fase 3; si todavía choca, lo que queda es un choque
   con otra rama de la corrida (o con el develop publicado) y se resuelve con la opción
   (b) — nunca mergeando esa otra rama dentro de esta.
4. **Opción (b), por repo con conflicto** (replica a mano los guards de
   `rebuild_develop.sh`, que aborta ante conflictos): `git fetch origin` → backup
   `git branch -f develop-backup-<fecha> origin/develop` (si `origin/develop` existe) →
   `git checkout -B develop $BASE_REF` → `git merge --no-ff origin/<rama>` → resolver
   conflictos → commitear → **correr la Fase 2c sobre ese `develop` local resuelto**
   (`suite_runner.py run <repo> --ref develop`, sin `--merge`: el commit local ya es el
   candidato) y solo si la Fase 2c termina en "publicar" → `git push --force-with-lease
   origin develop:develop` → verificar SHA local == origin → volver a la rama original.
   Los repos sin conflicto siguen la Fase 2c + Fase 3 normales.
5. **Criterios de resolución:** conservar la intención de ambos lados; prohibido
   resolver a ciegas tomando un lado completo (`-X ours` / `-X theirs`). Si el
   conflicto toca lógica de negocio y la resolución correcta no es obvia, detenerse
   y preguntar al usuario mostrándole las dos versiones en términos simples. Prohibido
   también resolver un choque entre dos ramas de la corrida mergeando una dentro de la
   otra: si una tarjeta depende de verdad de otra, esa dependencia se documenta en su
   plan como excepción de rama y se libera junto con ella o después — nunca se
   "arregla" acá.
6. Registrar lo hecho (rama actualizada, archivos resueltos y cómo) para incluirlo
   en el reporte final de la Fase 5.

## Fase 2c — Suite completa sobre el candidato (DEC-005)

> **Rapidez (2026-11-13, medido en los logs de las colas: el comando de Bash de una sesión muere a los 600 s y las suites largas morían sin resultado y se relanzaban igual):** lanza la suite de cada repo con `suite_runner.py run … --detach` y espérala con `suite_runner.py wait <id>` (repetir mientras diga `STILL_RUNNING`); nunca en primer plano. Los cupos de pruebas de la máquina (2, compartidos con los otros proyectos) se toman solos: si hay otras suites corriendo, esta espera su turno. Antes de clasificar con `attribute`, si TODOS los fallos comparten el mismo mensaje de error la causa es una sola: atribuye una muestra (una prueba por clase de prueba, máximo 8). Un comando muerto por tiempo (exit 124/143) nunca se relanza igual.

Es el **único** punto del flujo donde la suite completa corre antes de que QA vea el
código: el barrido del orquestador ya solo corre las pruebas dirigidas de cada tarjeta.
Aquí aparecen los daños a otros módulos, los choques entre tarjetas y los fallos
preexistentes — y aquí se corrigen, con el usuario presente. Avisar antes de empezar que
esta fase toma varios minutos por repo (más en `front`, que además compila).

1. **Correr, repo por repo, en el orden de `deploy_pruebas.deployable_repos`** (un repo
   sin suite automatizada se reporta como `skipped`), con las ramas ya confirmadas en
   la Fase 2 (y actualizadas en la 2b si hubo):
   ```
   python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py run <repo> \
       --ref <BASE_REF> --merge <rama1> [rama2...] --mode full \
       --out <scratchpad>/suite-<repo>.json
   ```
   Corre en el worktree propio del runner (`.dev-wt/.suite/<repo>`, reutilizado entre
   corridas para conservar la caché de Jest/Vitest), nunca en el checkout compartido.
   Exit `2` (`env_error`: Postgres abajo, poca memoria) o `3` (`timeout`) → **no seguir a
   ciegas**: mostrar el motivo (el runner trae el comando para levantar el stack:
   `docker compose up -d`) y preguntar si reintentar tras corregir el entorno, publicar
   sin suite (queda anotado en el reporte) o cancelar. Nunca interpretar un `env_error`
   como "las pruebas pasaron".
2. **Todo en verde** en todos los repos → seguir a la Fase 3 sin preguntar nada más.
3. **Hay fallos** → clasificarlos (re-corre solo los tests fallidos, no la suite):
   ```
   python3 .claude/skills/kanban-orchestrator/scripts/suite_runner.py attribute <repo> \
       --failures <scratchpad>/suite-<repo>.json --base-ref <BASE_REF> \
       --branches <rama1> [rama2...]
   ```
   Veredicto por test: `intermitente` (no se reprodujo), `preexistente_main` (ya falla en
   `main`), `rama:<rama>` (lo rompe esa rama sola) o `combinacion` (solo falla con las
   ramas juntas). Un fallo de `build` del front no se clasifica: se mira el log.
4. **Reporte simple + pregunta** (`AskUserQuestion`): tabla en lenguaje no técnico — qué
   pantalla/módulo cubre cada prueba que falla (no el nombre del test a secas), de quién
   es según el veredicto, y qué se propone. Opciones:
   - **Corregir ahora** (recomendada salvo que QA esté esperando el despliegue).
   - **Publicar igual**: se sigue a la Fase 3 con los fallos conocidos; quedan en el
     reporte final y en un comentario de la tarjeta de mantenimiento (ver punto 6).
   - **Cancelar**: no se publica nada; la rama de integración y el servidor quedan como
     estaban.
5. **Corregir ahora — dónde va cada corrección** (nunca sobre la rama de integración: es
   desechable y `/release-version` libera las ramas de las tarjetas directo a `main`, no
   esa rama — una corrección ahí se perdería al liberar):
   - `rama:<rama>` → en **esa rama**: worktree temporal sobre la rama existente
     (`create_worktree.sh <repo> <ID-DEL-PLAN>-<slug>` en modo reopen, o `git worktree
     add <tmp> origin/<rama>` si no viene de un plan), corregir, verificar con
     `suite_runner.py run <repo> --worktree <tmp> --mode targeted` + los tests que
     fallaban (`--only @<scratchpad>/suite-<repo>.json`), commit, `git push` normal
     (nunca force), quitar el worktree. Comentar en la tarjeta de esa rama qué se
     corrigió.
   - `preexistente_main` → en la **rama de mantenimiento**
     (`test_suite.maintenance.branch`): worktree temporal sobre
     `origin/fix/mantenimiento-pruebas` — si no existe todavía en ese repo, crearla desde
     `origin/main` (`git worktree add -b fix/mantenimiento-pruebas <tmp> origin/main`); si
     existe, primero `git merge --no-edit origin/main`. Corregir, verificar igual que
     arriba, commit, `git push` normal. Si la rama no estaba en la lista de esta corrida,
     agregarla al principio.
   - `combinacion` → depende de qué toca la corrección: si solo necesita código que ya
     existe en `main` (típico: un test que asumía datos o un orden que otra tarjeta
     cambió), va a la rama de mantenimiento; si necesita código que trae una de las
     tarjetas, va a la rama de esa tarjeta (la que se liberaría junto o después de la
     otra) y se anota en su plan como dependencia. En caso de duda, preguntar al usuario
     con las dos opciones explicadas en simple.
   - `intermitente` → no se corrige aquí; se anota en la tarjeta de mantenimiento.
   - Tras corregir: repetir la Fase 2c **solo con los tests que fallaban** sobre el
     candidato nuevo (`run <repo> --ref <BASE_REF> --merge <ramas actualizadas> --mode
     full --only @<scratchpad>/suite-<repo>.json`) — no hace falta repetir la suite
     entera. Si sigue fallando tras 3 intentos por test, volver al punto 4 con lo que
     quede.
6. **Tarjeta de mantenimiento** (`test_suite.maintenance.card_id`, "Mantenimiento de
   pruebas — suite automática"): por cada corrida con algo para ella, un comentario
   (`kanban_api.py comment-card <id> "<html>"`) con la fecha, los tests corregidos en su
   rama (repo, commit) y los que quedaron pendientes (intermitentes, o publicados igual).
   Nunca mover esa tarjeta ni ponerle tag `ia`.

## Fase 3 — (Re)construir develop y publicar

Por cada repo afectado, **en el orden en que aparecen en
`deploy_pruebas.deployable_repos`** (el dict se recorre tal cual — si el orden de merge
importa por dependencias reales entre repos, eso se refleja en el orden de las claves de
ese dict, no en un orden fijo escrito aquí), con el `BASE_REF` fijado para ese repo en
la Fase 1b:

```
bash <scripts>/rebuild_develop.sh <ruta_repo> <BASE_REF> <rama1> [rama2...]
```

El script: fetch fresco → backup `<rama de integración>-backup-<fecha>` (`develop-backup-<fecha>` por omisión; si `develop` ya existía) →
`checkout -B develop <BASE_REF>` → `merge --no-ff` de cada rama → `push
--force-with-lease origin develop:develop` (push `-u` normal si develop no existía) →
verifica SHA local == origin → vuelve a la rama en que estaba el checkout. Emite
`RESULT repo=... base=... old_sha=... new_sha=... backup=... status=ok`.

Si un repo falla: **detenerse ahí**, no continuar con los siguientes, y reportar qué
repos quedaron publicados y cuáles no (cada repo es independiente; el script restaura
su develop local y no pushea nada a medias). Un fallo de `--force-with-lease` significa
que alguien pushó develop entre el fetch y el push: reintentar el script de ese repo.

## Fase 4 — Sincronizar la carpeta remota del proyecto en el servidor

Por cada repo afectado: `bash <scripts>/sync_server.sh <server_dir>` (el `server_dir`
sale de `deploy_config.py repos` — puede ser distinto del nombre de carpeta local del
repo; usar siempre ese valor de configuración, nunca asumir que coinciden).

El script deja el repo del servidor exactamente en `origin/develop` con
`checkout -B` + `reset --hard` — **nunca** `git pull`: develop se publica con force
push y cualquier instalador que consuma ese código por clon suele exigir que su
`merge --ff-only origin/develop` interno sea trivial (patrón común en instaladores por
clon de rama).

Es **idempotente**: si esta fase falla (red, etc.), el remoto git ya tiene el estado
bueno y basta reejecutar `sync_server.sh` del repo que faltó.

## Fase 4b — Actualizar tarjeta(s) Kanban asociada(s) (automático, sin preguntar)

*(Requiere que el skill `kanban-orchestrator` de este mismo repo ya esté disponible,
con su script `kanban_api.py` y el board configurado en `config.local.json`
(`board_id`, `columns`, `tags`) — si todavía no existe en este workspace, esta fase no
tiene nada que hacer y se omite sin bloquear el resto del despliegue.)*

Tras publicar `develop` (Fase 3) y sincronizar el servidor (Fase 4), por cada rama
desplegada en esta corrida, reflejar el resultado en el Kanban si esa rama viene del
flujo de planes de este mismo repo (`task-board`). Esto es puramente informativo sobre
un despliegue que el usuario ya confirmó en la Fase 2/2b — no requiere una nueva
confirmación.

1. **Resolver rama → tarjeta**: buscar en `plan/*.md` y `plan/completed/*.md` (de este
   mismo repo) el archivo cuya línea `Branch:` empiece con esa rama exacta (puede traer
   anotaciones entre paréntesis después, ej. `Branch: feature/x   (desde main @ abc1234)`).
   Leer de ese mismo archivo la línea `Kanban card: <id>`. Si ninguna rama de esta
   corrida tiene un plan asociado, no hay nada que hacer en esta fase — seguir directo a
   la Fase 5.
2. Por cada tarjeta encontrada, consultarla:
   `python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py card <id>`
   (mismo `config.local.json` que usa `deploy_config.py`, mismo tablero).
3. **Condición para mover automáticamente**: la tarjeta está hoy en la columna "En
   Desarrollo" (`config.columns.en_desarrollo`) **y** ya está terminada — todas las
   `KanbanChecklistItem` de todos sus `checklists` tienen `is_done: true`
   (equivalente: `effective_progress == 100`). Si se cumple:
   - `kanban_api.py move <id> <config.columns.por_probar>`
   - `kanban_api.py tag-add <id> <config.tags.release>`
   - `kanban_api.py comment-card <id> "<resumen simple: repos, SHA de develop publicado>"`
4. Si la tarjeta existe pero NO cumple la condición (está en otra columna, o le quedan
   tareas sin terminar), **no tocarla** — anotar el motivo en el reporte de la Fase 5
   (ej. "la tarjeta 215 sigue en Sprint / le faltan 2 tareas — no se movió").
5. Un fallo al contactar la API del Kanban en esta fase se reporta pero **no revierte ni
   bloquea** lo ya publicado en git/servidor — el código y el servidor quedan igual de
   desplegados independientemente de si el Kanban se pudo actualizar.

## Fase 5 — Verificación final y reporte

1. Por repo: comparar los 3 SHAs — `git rev-parse develop` local, `git ls-remote
   origin refs/heads/develop`, y el `sha=` que imprimió `sync_server.sh`. Cualquier
   discrepancia = FALLO, detallarla.
2. Reporte final en la conversación (tabla): repo | base usada (main recreado /
   develop actual) | ramas mergeadas | SHA develop viejo → nuevo | rama backup |
   estado servidor | commits descartados (vacío si la base fue develop actual).
3. Suite de la Fase 2c: tabla repo | pruebas | resultado | duración | fallos y veredicto |
   qué se corrigió y en qué rama | decisión del usuario (corregir/publicar igual).
4. Si la Fase 4b encontró alguna tarjeta asociada, agregar otra tabla: tarjeta |
   rama | columna antes → después | tag Release | comentario dejado (o el motivo por el
   que no se movió, si no cumplía la condición).
5. Recordar el paso siguiente (manual, fuera de este skill): el equipo de QA ya puede
   probar el entorno de pruebas con el `develop` recién sincronizado. Si el entorno de
   pruebas necesita reconstruir o reiniciar servicios para tomar el código nuevo, eso se
   hace por la vía propia del proyecto — este skill solo deja `develop` publicado y la
   carpeta remota alineada con él.

## Cierre normalizado

La ÚLTIMA línea de la salida final del proceso es exactamente `RESULTADO: OK` o
`RESULTADO: BLOQUEADA — <motivo>`. Opcionalmente, justo antes, una línea JSON de detalle.
Una sesión que se detiene a esperar una confirmación humana (Fase 1b, 2, 2b o 2c) NO imprime
esa línea: solo se imprime cuando el proceso termina de verdad, tras el reporte de la Fase 5
o al cancelarse.

## Reglas duras

- **Prohibido** tocar `main`, `master` o `stage` en cualquier repo, local o remoto.
  Este proceso escribe `develop` y — únicamente dentro de la Fase 2b, con reporte
  simple y confirmación explícita previa — la(s) rama(s) que se están desplegando.
  A la rama desplegada nunca se le hace force push.
- **Prohibido** ejecutar las fases 2b y 3–4 sin la confirmación explícita del usuario
  tras mostrarle, en lenguaje simple, qué se va a hacer y qué commits se descartarán.
- **Prohibido** asumir la base de `develop` cuando ya existe publicado: la Fase 1b
  **siempre** pregunta explícitamente si se recrea desde `origin/main` o se construye
  sobre el `develop` actual — nunca se elige por defecto ni en silencio. Si el usuario
  elige "construir sobre el actual" pero algún repo afectado no tenía `develop`
  todavía, ese repo puntual se crea igual desde `origin/main` — avisarlo explícitamente
  antes de la confirmación de la Fase 2, repo por repo.
- Los conflictos de merge solo se resuelven dentro de la Fase 2b (nunca en silencio ni
  tomando un lado completo a ciegas). Si la resolución correcta de un conflicto de
  lógica de negocio no es obvia, detenerse y preguntar en vez de adivinar.
- **Prohibido** publicar la rama de integración (Fase 3) sin haber pasado por la Fase 2c
  en cada repo afectado con suite (DEC-005). Si el usuario elige "publicar igual" con
  fallos o sin suite por un `env_error`, queda dicho en el reporte final y en la tarjeta
  de mantenimiento. **Prohibido** corregir un fallo de la suite directamente sobre la
  rama de integración: va a la rama de la tarjeta o a la rama de mantenimiento (Fase 2c,
  punto 5).
- **Prohibido** correr pruebas con `npm test`/`npx jest`/`npx vitest` directo en este
  skill — toda corrida pasa por `suite_runner.py` (candado global, chequeo de salud,
  tiempo máximo).
- **Prohibido** mergear `origin/develop` — o cualquier otra rama `feature/...` — dentro de
  la rama de una tarjeta, en cualquier fase. "Poner la rama al día" significa
  únicamente `git merge origin/main`. Una rama con `develop` adentro deja de poder
  liberarse sola con `/release-version` y hay que reconstruirla (rama nueva desde
  `origin/main` + `cherry-pick` de sus commits propios, con backup previo).
- **Prohibido** guardar contraseñas: el acceso al servidor es solo por clave SSH
  (`deploy_pruebas.server.ssh_key`). Nunca se guarda ninguna credencial en
  `config.local.json` ni en ningún otro archivo del skill.
- Todo `develop` anterior queda respaldado en la rama local `develop-backup-<fecha>` y
  además su contenido siempre es reconstruible desde las ramas feature que lo formaron.
- La Fase 4b es la única acción de este skill sin confirmación explícita — es un reflejo
  informativo de un despliegue que el usuario ya confirmó en la Fase 2/2b. Solo mueve una
  tarjeta si coincide exactamente con la condición (En Desarrollo + 100% terminada); ante
  cualquier duda o dato ambiguo, no tocar la tarjeta y dejarlo anotado en el reporte.
