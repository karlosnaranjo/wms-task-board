# Ejecución por cola — una sesión limpia por tarjeta

> Parte de `task-board/`. Cómo se desarrolla una serie de tarjetas sin parar y sin acumular contexto: un script fuera de Claude abre una sesión nueva (`claude -p`) por tarjeta. Índice y reglas permanentes: `../CLAUDE.md`.

## Qué es y cuándo se usa

`tasks/_scripts/run_queue.py` recorre una **cola** (`tasks/_queues/<NOMBRE>.json`) y, por cada tarjeta lista, lanza una sesión independiente que corre `/kanban` sobre esa sola tarjeta y hace todo el flujo (plan → aprobación → tareas → Sprint → desarrollo → fusión a `main`). Sirve para **cualquier grupo de tarjetas**, no solo uno: se crea otro `<NOMBRE>.json` y se lanza igual.

Es el flujo de Sprint del orquestador (DEC-006), no una cadena aparte: cada sesión sigue sus reglas (un agente por tarea, Sonnet siempre, máx. 2 en paralelo en repos distintos, pruebas solo dirigidas). Lo único que cambia es quién abre la sesión y que el dueño autoriza de antemano aprobar el plan.

## Uso

```bash
cd task-board
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json --dry-run      # muestra el orden y las oleadas, no lanza nada
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json --only COB-01  # piloto: una tarjeta
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json                # toda la cola (2 sesiones a la vez)
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json --validate     # solo revisa el JSON (ids, repos, dependencias, ciclos)
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/ASI.json --dry-run --assume-external-done   # ver el plan completo aunque falten series de las que depende
```

Las colas viven en `tasks/_queues/<NOMBRE>.json` (se arman con la lista de tarjetas y sus dependencias `after`). Para desarrollar varias series a la vez, juntarlas en **una sola cola** (un solo planificador): dos colas lanzadas por separado no se coordinan y podrían usar el mismo repo al mismo tiempo.

Para dejarlo corriendo aunque se cierre la terminal: `nohup python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json > /dev/null 2>&1 &` (o dentro de `tmux`). Se puede detener con Ctrl-C o `kill`: termina las sesiones hijas y guarda el estado; al relanzar, retoma (lo ya fusionado a `main` se detecta solo).

Requisitos: Docker arriba (el script levanta `postgres` si está apagado), sesión de Claude Code válida en `~/.claude` (la carpeta `~/.claude-kreanet` falla sin pantalla con error 403 de facturación; usar `--config-dir` solo si se arregla), y la terminal fuera de otra sesión de Claude.

## Formato de la cola

```json
{
  "name": "COB",
  "max_parallel": 2,
  "context_note": "texto corto que se pasa a cada sesión (documento de análisis de la serie, reglas propias)",
  "order": ["COB-01", "COB-03"],
  "cards": [
    {"number": "COB-01", "id": 232, "repos": ["back", "front"], "depends": []},
    {"number": "COB-03", "id": 234, "repos": ["back"], "depends": ["COB-01"]}
  ]
}
```

- `order` es la prioridad: de las tarjetas listas se lanza primero la que aparece antes.
- Una tarjeta está **lista** cuando todas sus `depends` están fusionadas a `main` (se verifica con git, no por la columna del Kanban).
- **`external`** (opcional): `{"CHT-00": 249}` declara con su id las tarjetas de **otra serie** de las que depende alguna tarjeta de esta cola. Se dan por hechas cuando su rama `feature/<número>-<id>-*` ya está fusionada a `main` (se revisa con git cada 5 min); mientras no, la tarjeta espera y al final el script avisa cuáles esperan qué. `--assume-external-done` las da por hechas (para ver el plan en `--dry-run`).
- **`include`** (opcional): `{"name": "COM", "include": ["MUR.json", "CHT.json"], "order": [...]}` junta las tarjetas de otras colas (rutas relativas a la carpeta de colas) en una sola. Cada tarjeta conserva el `context_note` de su cola de origen; si no hay `order` propio se usa el de cada cola incluida, una tras otra.
- Cada tarjeta puede traer su propio `context_note` (tiene prioridad sobre el de la cola).
- Antes de lanzar, el script **valida** la cola y se detiene si hay: tarjeta repetida, `id` faltante, `repos` fuera de back/front/app/web o más de los permitidos por el `size_gate`, dependencia que no está en la cola ni en `external`, `order` con tarjetas inexistentes o ciclos.
- **Dos sesiones simultáneas nunca comparten repo** (`repos` disjuntos): por eso nunca hay dos migraciones ni dos reinicios del back a la vez.
- Con `--only`, las dependencias de la cola fuera de la selección se dan por cumplidas; las `external` se siguen verificando con git.
- Una tarjeta se detecta como terminada por su rama `feature/<número>-<id>-*` fusionada a `main` en alguno de los repos de la cola (`back`, `front` o `task-board`). Una tarjeta que solo cambia `context/` (no versionado) nunca se detecta: toda tarjeta de la cola debe tocar al menos uno de esos repos.

## Qué hace el script por tarjeta

1. Comprueba Docker/Postgres. Pone el tag `ia` y la asignación a `developer.user_id` (el barrido filtra por ambos).
2. Lanza `claude -p` (Sonnet, sin pedir permisos) con el prompt de `tasks/_queues/PROMPT_TARJETA.md`. La sesión termina con una línea `RESULTADO: OK` o `RESULTADO: BLOQUEADA — <motivo>`.
3. Vigila (`tasks/_scripts/queue_guard.py`): tope por sesión de `sprint_budget.session_ceiling_hours`; atasco = 20 min sin ningún evento real de la sesión o sus subagentes (el crecimiento del log ya no cuenta: los `tool_progress` lo inflaban); bucle de pruebas = 2 comandos de prueba muertos por el tope del comando; en cualquiera de los tres casos mata la sesión y reintenta una vez con un aviso en el prompt (la sesión nueva reanuda, no rehace). **Cuota de Claude:** si la sesión choca con un límite («You've hit your … limit» o `rate_limit_event` ≠ `allowed`), el runner pausa hasta el reinicio de la ventana sin gastar reintentos, y no lanza sesiones nuevas si otra cola ya vio la ventana de 5 h casi agotada (lectura compartida en `~/.cache/queue_guard/quota.json`).
4. Verifica con git que la rama `feature/<número>-<id>-*` quedó fusionada a `origin/main` en todos los repos donde se creó y que no queda ninguna sin fusionar.
5. Si falla dos veces, la marca `failed`, las tarjetas que dependen de ella quedan `blocked` y sigue con las independientes.
6. Reescribe el estado (`tasks/_queues/<NOMBRE>.state.json`, no versionado) y el traspaso `TRASPASO_<NOMBRE>.md`: estado, intentos, duración y consumo de la sesión principal.

Logs: `tasks/_logs/<NOMBRE>/<número>.log` (JSON por línea; `jq -r 'select(.type=="assistant") | .message.content[]? | select(.type=="text") | .text'` para leerlo). El consumo del traspaso es el de la sesión principal; los agentes de cada tarea lo anotan en su `CONTRATOS.md`.

## Flujo de cada tarjeta (lo que la sesión debe hacer)

Atajo de este proyecto sobre el flujo de Sprint (`docs/flujo-*.md`); el dueño lo autorizó por adelantado, no se pregunta.

1. **Plan**: si no existe, redactarlo en `plan/<ID>.md` (Backlog). Si ya existe plan, tareas o worktree, reanudar. El plan debe caber en el `size_gate` (máx. 8 tareas `claude` y 2 repos); si no cabe aunque se ajuste, terminar `BLOQUEADA`.
2. **Aprobar** el plan (`Status: approved`) y crear tareas e ítems: `python3 tasks/_scripts/gen_tasks.py <card> plan/<ID>.md`; mover Backlog → Sprint → En Desarrollo.
3. **Worktrees**: `bash .claude/skills/kanban-orchestrator/scripts/create_worktree.sh <repo> <ID> origin/main`; base en `tasks/_scripts/bases/<ID>.<repo>`; dependencias con `PLAN_WT=<ID> tasks/_scripts/{back,front}-test.sh --install` (el task-board no necesita instalación).
4. **Desarrollo**: agentes `factory-back|front|taskboard` (`subagent_type`; `factory-taskboard` cuando el repo de la tarea es el propio `task-board`; prompt solo con id del plan y número de tarea), un agente por tarea, máx. 2 en paralelo en repos distintos, siempre Sonnet. Avance con `tasks/_scripts/task_status.py --dir tasks/<ID> start|done N`. Al cerrar cada tarea, anotar tokens y llamadas en `CONTRATOS.md`.
5. **Pruebas solo dirigidas**: `PLAN_WT=<ID> tasks/_scripts/*-test.sh "<patrón>"` (`taskboard-test.sh` para el task-board), nunca la suite completa.
6. **Cierre**: documentación de cada repo reescrita al estado actual (`check_docs_size.py`); con `qa_docs.flags.generate_qa_consultor=false` no se genera QA; plan a `plan/completed/` con `Status: qa`; la tarjeta queda en "En Desarrollo". Tareas manuales (probar en tablet o teléfono, revisión legal) se anotan como pendientes en `CONTRATOS.md` y **no se espera por ellas**.
7. **Fusión a `main`** (solo typecheck, sin suite completa): worktree temporal detached en `origin/main` → `git merge --no-ff feature/<ID>` → `git push origin HEAD:main` en cada repo tocado; `merge --ff-only` en los checkouts compartidos solo si no solapan con cambios sin commitear del dueño (nunca tocarlos); si el back cambió: `docker compose restart back` y, dentro del contenedor, `npm run migrate`.
8. Nunca `push --force`, nunca saltarse un typecheck que falla. Si algo falla dos veces en lo mismo: terminar `BLOQUEADA — <motivo>` dejando commits y estado anotados en `CONTRATOS.md`.

## Estado y control desde Factory

El ejecutor publica su estado en un archivo y lee órdenes de otro; Factory (o el operador a mano) solo toca esos dos archivos, nunca el proceso.

**Estado** — `tasks/_queues/<NOMBRE>.status.json` (no versionado, esquema 1). Lo escribe `run_queue.py` de forma atómica en cada vuelta del bucle (cada `POLL_SECONDS` = 20 s) y una última vez al salir, también tras Ctrl-C / `kill` (`queue_status.py`: `build_status` es pura, `write_status` escribe). Campos:

- `schema` (1), `queue`, `project` (`factory`), `pid`, `heartbeat` (ISO con zona), `stage` (`develop`) y `stages[]`: `{name, status, outcome, notes}`, con `status` ∈ `pending | running | done | skipped`.
- `state` de la cola: `queued | running | paused | done | failed | cancelled`. `paused` solo se ve cuando no queda ninguna sesión activa; al final es `cancelled`, `done` (todas las tarjetas `done`), `failed` (alguna `failed` o `blocked`) o el último estado de marcha.
- `cards[]`: `key`, `id`, `title`, `status` (`queued | running | done | failed | blocked`), `attempts`, `started`, `seconds`, `result` (`OK | BLOQUEADA | FALLÓ | null`, sale de la línea `RESULTADO:` de la sesión), `note`, `after`, `repos`, `account` (clave de la cuenta con que corrió) y `stages`: `{etapa: {outcome, notes}}`, con una entrada por cada etapa de `stages[]`.
- `usage`: `{account, five_hour, seven_day, resets_at}` de la última sesión con dato de cuota, o `null`.
- `attention[]`: `{kind, card, msg}` con `blocked`/`failed` por tarjeta y, si la cola está pausada, `quota` (pausa por cuota) o `paused` (por orden).
- `summary`: `{cards_total, cards_complete, result}`. Una tarjeta está completa cuando su `outcome` es `ok` o `con_avisos` en todas las etapas que no se omitieron (`skipped`).

**Resultado por etapa.** `status` dice si la etapa **terminó**; `outcome` dice si **terminó bien**: una etapa `done` puede ser `fallida`. `notes` es una frase corta (máx. 200 caracteres) que explica el resultado.

| `outcome` | Cuándo se usa |
|---|---|
| `ok` | La etapa o tarjeta cumplió lo pedido sin nada que revisar. |
| `con_avisos` | Terminó, pero deja algo que el operador debe mirar. |
| `bloqueada` | No pudo avanzar por algo externo a ella (p. ej. una tarjeta que terminó `BLOQUEADA`). |
| `fallida` | Intentó y falló. |
| `omitida` | No se ejecutó (etapa `skipped`, o etapa sin tarjetas). |

`summary.result` ∈ `ok | con_avisos | incompleta`, y es `null` mientras la cola corre (`queued | running | paused`). Al terminar es `incompleta` si la cola quedó `cancelled` o `failed`, si alguna tarjeta no está completa o si alguna etapa quedó `bloqueada` o `fallida`; si no, `con_avisos` cuando algún outcome lo es, y `ok` en el resto.

El ejecutor de Factory solo corre la etapa `develop`, así que su `outcome` se deriva del estado de la tarjeta: `done` → `ok`, `failed` → `fallida`, `blocked` → `bloqueada`; el de la etapa es el más grave de sus tarjetas (`fallida` > `bloqueada` > `con_avisos` > `ok`) y `omitida` si no tiene tarjetas. Una tarjeta aún sin terminar queda con `outcome` `null`.

**Compatibilidad.** `schema` sigue en 1 y `outcome`, `notes`, `cards[].stages` y `summary` son opcionales: un status sin ellos es válido y quien lo lee debe tolerar su ausencia (el agente lo reenvía tal cual). `queue_status.py` es el mismo módulo que el del ejecutor de Enpiso salvo `PROJECT` y `STAGES`.

```json
{"schema": 1, "queue": "FAC", "project": "factory", "pid": 4242, "heartbeat": "2026-01-01T10:00:00-05:00",
 "state": "running", "stage": "develop",
 "stages": [{"name": "develop", "status": "running", "outcome": null, "notes": ""}],
 "cards": [{"key": "FAC-01", "id": 301, "title": "…", "status": "running", "attempts": 1, "started": null,
            "seconds": null, "result": null, "note": "", "after": [], "repos": ["back"], "account": "k1",
            "stages": {"develop": {"outcome": null, "notes": ""}}}],
 "usage": {"account": "k1", "five_hour": 0.4, "seven_day": 0.1, "resets_at": null}, "attention": [],
 "summary": {"cards_total": 1, "cards_complete": 0, "result": null}}
```

**Control** — `tasks/_queues/<NOMBRE>.control.json` (no versionado). Lo escribe Factory; el ejecutor lo relee en cada vuelta (`queue_control.py`: `read_control`, solo lee y nunca lanza: un archivo ausente, roto o con campos inválidos se ignora).

```json
{"seq": 3, "command": "pause", "account_order": ["k2", "k1"]}
```

- `seq` (entero, obligatorio) identifica la orden: se aplica **una sola vez**; el último `seq` visto se guarda como `_control_seq` en `.state.json`, así que sobrevive a un reinicio. Para dar otra orden se sube `seq`.
- `command` (opcional):
  - `pause`: no se lanzan tarjetas nuevas y las activas terminan solas; el `status` pasa a `paused` solo cuando ya no hay sesiones.
  - `resume`: vuelve a lanzar tarjetas.
  - `cancel`: termina las sesiones, deja sus tarjetas en `pending` con la nota «cancelada por orden» **sin gastar intento**, y la cola sale con estado `cancelled`.
- `account_order` (opcional): lista de claves de cuenta que pasan a ir primero (el resto conserva su `position`); se guarda como `_account_order` en `.state.json` y solo tiene efecto con `--accounts`. Puede venir sin `command`.
- En pausa por orden el proceso sigue vivo leyendo el control para esperar `resume` o `cancel`.

## Varias cuentas de Claude

Sin `--accounts` todo funciona como siempre (una sola cuenta, `--config-dir` opcional). Con él, el ejecutor reparte las tarjetas entre cuentas para seguir cuando una agota su cuota.

```bash
python3 tasks/_scripts/run_queue.py --queue tasks/_queues/FAC.json --accounts tasks/_queues/cuentas.json --pause-at 0.9
```

`--accounts` es un archivo JSON (no versionar el real) con una lista de cuentas; `--config-dir` y `--accounts` son excluyentes y el script se detiene si se pasan juntos.

```json
[{"key": "k1", "config_dir": "~/.claude", "token_env": "CLAUDE_TOKEN_K1", "active": true, "position": 0},
 {"key": "k2", "config_dir": "~/.claude-k2", "token_env": "CLAUDE_TOKEN_K2", "active": true, "position": 1}]
```

- `key` (única) y `config_dir` (carpeta existente) son obligatorios; `token_env` (opcional), `active` (por omisión `true`) y `position` (por omisión, el lugar en la lista). Una lista vacía, claves repetidas o tipos incorrectos se rechazan al arrancar con la lista de errores (`queue_accounts.py`).
- **El token nunca va en el archivo ni en disco**: `token_env` es el **nombre** de una variable de entorno del proceso que lanza la cola; su valor se copia a `CLAUDE_CODE_OAUTH_TOKEN` solo en el entorno de la sesión hija. Si la variable no está definida, se avisa y esa cuenta no se usa; sin ninguna cuenta activa con su token, la cola no arranca.
- **Una cuenta por tarjeta**, nunca se cambia a mitad de sesión. Se elige la primera cuenta activa y apta, por `position` (o por `account_order`). Apta = uso de la ventana de 5 h por debajo de `--pause-at` (0.9 por omisión, entre 0 y 1) y sin una cuota rechazada con reinicio futuro.
- Cuota por cuenta: cada sesión anota su lectura en `~/.cache/queue_guard/quota.<cuenta>.json` (ventana de 5 h y de 7 días, `queue_guard.py`); sin cuenta se sigue usando el `quota.json` compartido.
- Si una sesión choca con el límite, esa cuenta se marca agotada hasta su reinicio y la tarjeta se reintenta con la siguiente cuenta **sin gastar intento**. Si ninguna cuenta es apta, la cola queda `paused` con razón `quota` (un `attention` de tipo `quota`) hasta el reinicio más próximo (60 s de margen, tope 6 h; 20 min si no se conoce) y las sesiones ya en marcha terminan sin que se lancen más.

## Pruebas del ejecutor

Viven en `tasks/_scripts/tests/` (unittest, `test_queue_*.py`: estado y resultado por etapa, control, cuotas por cuenta, cuentas, estado de ejecución y ciclo completo):

```bash
python3 -m unittest discover -s tasks/_scripts/tests -p "test_queue_*.py"   # desde la raíz de task-board; la de ciclo completo tarda ~20 s
```

## Factory desarrolla a Factory

Una cola de tarjetas de Factory reinicia el back (`docker compose restart back`) y migra la base (`npm run migrate`), y ese back es el mismo que coordina la ejecución cuando la cola se lanza desde la pantalla de Colas. Qué pasa en cada caso:

- **Cola lanzada a mano por terminal** (el caso normal hoy): no hay interacción. `run_queue.py` es un proceso del host que solo escribe `<NOMBRE>.status.json`; que el back caiga, reinicie o migre no lo toca. Esta es la forma segura de desarrollar Factory con Factory.
- **Cola lanzada desde Factory**: el agente de trabajo y `run_queue.py` (su proceso hijo, en su propio grupo) viven en el host, fuera de Docker, así que el reinicio del contenedor no los mata. Lo que importa es el tiempo que el back queda sin responder:
  - La API del agente reintenta 4 veces (1, 2 y 4 s). Un latido o un envío de registros que sigue fallando solo se anota; los registros pendientes se reenvían en el turno siguiente.
  - El trabajo tiene un *lease* de 120 s y el vigilante de caídas declara `down` si pasan más de 120 s sin latido y el trabajo ya no está vivo.
  - Con el back de vuelta antes de 120 s (reinicio normal: entre 5 y 25 s en el log de compilación y arranque), el siguiente latido extiende el lease y no pasa nada.
  - Con más de 120 s (error de compilación que impide arrancar Nest, `npm install` en el arranque, Postgres caído, migración larga), el primer latido recibe 409 «lease vencido»: el agente da el trabajo por perdido y **cancela el proceso**, matando `run_queue.py` y las sesiones de la tarjeta en curso a mitad de trabajo. El vigilante crea una ejecución nueva (máx. 2 intentos) que retoma lo ya hecho; si falla otra vez la cola queda `failed`.
- **Migración sobre las tablas del propio orquestador** (trabajos, ejecuciones, agentes): corre con `exec` dentro del contenedor, separada del servidor, pero si cambia el contrato del reporte de estado mientras el agente (ya cargado en memoria, versión anterior) sigue reportando, esos reportes se rechazan con 400 y la pantalla deja de actualizarse hasta reiniciar el agente.
- Cada fusión a `main` con `merge --ff-only` en el checkout compartido hace que Nest recargue por el watch: reinicios de segundos que el vigilante tolera.

Reglas mientras Factory se desarrolla a sí mismo:

1. Lanzar la cola por terminal; desde Factory solo con un back de control que no sea el que las tarjetas modifican.
2. Antes de reiniciar el back, comprobar que compila (`docker compose exec -T back npx tsc --noEmit -p tsconfig.build.json`); un reinicio con error de tipos deja el back caído más de 120 s.
3. Una tarjeta que cambia el contrato del agente o del reporte de estado se fusiona al final de la cola y el agente se reinicia después.

Registro de Factory como proyecto de sí mismo (cliente, servidor de trabajo, proyecto con su workspace, conexión Kanban y agente) se hace desde las pantallas de Factory con credenciales propias: el token del Kanban y la clave del agente nunca se escriben en archivos ni se cargan por script.

## Trampas

- Pruebas: cupos de máquina compartidos entre ENPISO, ONCE y FACTORY (`~/.cache/queue_guard/heavy/`, 2 por defecto, `QUEUE_HEAVY_SLOTS`); en los `*-test.sh` hay `--detach` / `--wait <id>` y el modo normal ya no incluye `tsc`/lint (usar `--check`). Ver `tasks/_scripts/_heavy.sh`.

- Los `dist/` que deja el contenedor del back en un worktree quedan con dueño root: `nest build` desde el host falla; verificar tipos con `docker compose exec -T back npx tsc --noEmit -p tsconfig.build.json`.
- En modo `-p` los agentes se lanzan en segundo plano por defecto y la sesión principal terminaría su turno "esperando avisos"; el proceso sale a los 10 min y el trabajo queda a medias. El script define `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` en las sesiones hijas para que cada agente (y cada comando largo) se espere en la misma llamada. No quitarlo.
- Si Postgres local está apagado, las pruebas fallan sin explicar por qué; el script lo levanta antes de cada lanzamiento.
- No lanzar el script desde dentro de otra sesión de Claude Code sin limpiar el entorno (`CLAUDE_CODE_*`); el script ya lo limpia para sus hijos.
