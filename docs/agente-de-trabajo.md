# Agente de Trabajo de Factory

> Parte de `task-board/`. Un proceso Python (solo biblioteca estándar) que corre en la máquina del desarrollador, reclama trabajos de Factory por HTTPS y los ejecuta ahí: procesos de un proyecto, colas de tarjetas y órdenes sobre una cola en marcha. El lado del servidor (trabajos, cola, cuentas de Claude) vive en `back/docs/modulos/jobs.md`, `queue-runs.md` y `claude-accounts.md`. Cómo corre una cola por dentro: `ejecucion-por-cola.md`.

## Qué hace

El agente **siempre llama a Factory** (nunca recibe conexiones): cada `pollSeconds` reclama trabajos con `POST /agent/jobs/claim` mientras tenga menos de `maxConcurrent` en curso, un hilo por trabajo. Autentica con su clave (`Authorization: Bearer fag_...`). Mientras un trabajo corre manda latidos y registros en lotes; si Factory pide la cancelación, mata el proceso. Al terminar cierra el trabajo (`succeeded`, `failed` o `cancelled`).

| Archivo | Responsabilidad |
|---|---|
| `agent/__main__.py` | Entrada (`python3 -m agent --config <ruta>`): configuración, candado de instancia, chequeos de arranque, registro de colas, bucle. |
| `agent/config.py` | `load_config`/`parse_config` -> `AgentConfig`; el error nombra el campo, nunca el valor. |
| `agent/api.py` | `ApiClient`: reintentos solo en red/5xx, un método por endpoint. |
| `agent/logsafe.py` | `Redactor`: todo secreto conocido se reemplaza por `***` en registros, cierres y trazas. |
| `agent/runner.py` | Lanza el proceso (sin shell, grupo propio), límites, carpeta confinada, candados de cupo y de proyecto. |
| `agent/worker.py` | Bucle de trabajos, latido, registros, cancelación y `run_process`. |
| `agent/procs.py`, `agent/startup.py` | Registro de procesos vivos y chequeos de arranque (huérfanos, llaves SSH, workspaces, modo de límites). |
| `agent/queues.py`, `agent/accounts.py`, `agent/skills.py` | `run_queue`/`control_queue`, selección de cuentas de Claude y procesos tipo skill. |
| `agent/conversation.py` | Ejecutor genérico de conversación con Claude: origen del modelo, `argv` de solo lectura, lectura del resultado, plazo y cancelación. Lo usan `chat.py` y `split.py`. |
| `agent/chat.py` | Turno de conversación con la IA sobre un requerimiento: contexto, adjuntos, prompt, Claude de solo lectura y resultado estructurado. |
| `agent/chat_session.py` | Chat libre de un requerimiento (`chat_session`): sesión viva con mensajes por turnos, respaldo de turno suelto, internet condicionado y fuentes. |

## Configuración

Un JSON (ruta: `--config` > variable `FACTORY_AGENT_CONFIG` > `agent/agent.json`) más **una sola variable de entorno con la clave**, `FACTORY_AGENT_TOKEN` (debe empezar por `fag_`). Un `token` dentro del JSON se rechaza. Plantillas: `agent/agent.example.json` y `agent/agent.env.example` (copiar a `~/agent/agent.env`, `chmod 600`).

```json
{
  "factoryUrl": "https://factory.example.com",
  "pollSeconds": 5,
  "maxConcurrent": 3,
  "stateDir": "~/.cache/factory-agent",
  "workspaces": {
    "PROJECT_ID": { "path": "/home/USUARIO/proyectos/mi-proyecto", "runnerFeatures": ["accounts", "max-parallel", "status"] }
  },
  "limits": { "memoryMb": 6144, "cpuPercent": 400, "tasks": 2048 },
  "heavySlots": 2,
  "heavyProcessCodes": ["deploy_to_test", "update_tenant", "qa_with_ai"],
  "sshAllowedFingerprints": ["SHA256:..."]
}
```

| Clave | Por omisión | Qué es |
|---|---|---|
| `factoryUrl` | obligatoria | `https`; `http` solo para `localhost`/`127.0.0.1`/`::1`. |
| `pollSeconds`, `maxConcurrent` | 5, 3 | Intervalo de reclamo y trabajos simultáneos. |
| `workspaces` | obligatoria, no vacía | `projectId` de Factory -> carpeta **absoluta y existente** del proyecto en esta máquina. Un trabajo de un proyecto sin workspace falla («workspace no configurado»). |
| `workspaces.*.runnerFeatures` | `[]` | Qué opciones entiende el ejecutor de colas de ese proyecto (ver «Colas»). |
| `stateDir` | `~/.cache/factory-agent` | Candado de instancia, registro de procesos, candados por proyecto, archivos de cuentas y registro de colas. |
| `limits` | 6144 MB, 400 %, 2048 tareas | Tope por proceso lanzado. |
| `defaultModel` | `sonnet` | Último recurso: modelo de Claude para la conversación y la división de tarjetas cuando el trabajo no trae `payload.model`. El modelo elegido en Factory siempre manda sobre él. |
| `heavySlots`, `heavyProcessCodes` | 2, los tres códigos del ejemplo | Cupos y códigos de proceso «pesados» (ver «Límites y candados»). |
| `sshAllowedFingerprints` | `[]` | Huellas de las llaves de `~/.ssh` que sí pueden estar. |

Cualquier clave desconocida (por ejemplo `_comment`) se ignora. Variables de entorno que el agente lee además: `QUEUE_HEAVY_DIR` (carpeta de cupos pesados, por omisión `~/.cache/queue_guard/heavy`) y `QUEUE_HEAVY_SLOTS` (manda sobre `heavySlots`).

## Tipos de trabajo

El agente reclama solo `run_queue`, `control_queue` y `run_process`; un tipo sin manejador falla con «tipo de trabajo desconocido».

- **`run_process`**: pide a Factory el comando ya resuelto (`GET /agent/jobs/:id/process` -> `argv`, `workdir`, `code`); Factory es quien arma el `argv`, el agente no interpreta nada. `argv` nulo = proceso nativo de Factory: falla («proceso nativo no se ejecuta en el agente») salvo que sea la conversación con la IA (ver abajo). `workdir` se resuelve **dentro** del workspace (`resolve_cwd`: rechaza rutas absolutas, `..`, bytes nulos y enlaces que escapan). Se lanza **sin shell**, en su propio grupo de procesos, con un entorno limpio (solo `PATH`, `HOME`, `LANG`, `TZ`, `USER`; se descartan `CLAUDE_*` y `CLAUDECODE` heredados y nunca llega la clave del agente). Éxito = código de salida 0; el cierre lleva `result = {resultLine, detail}` (`resultLine` = la línea `RESULTADO: OK|FALLÓ|...` completa). Fallo = «el proceso terminó con código N» más la línea de resultado o las últimas líneas.
- **`run_queue`**: ver «Colas».
- **`control_queue`**: escribe una orden para una cola ya lanzada por este agente.
- **Proceso tipo skill**: un `run_process` cuyo `argv[0]` es exactamente `claude` usa una cuenta de Claude de Factory (ver «Cuentas»).
- **Conversación con la IA**: un `run_process` nativo (`argv` nulo) con código `analyze_requirement` ejecuta un turno de la conversación de un requerimiento (con `args.conversationId`) o el análisis de una pasada (sin él; botón Analizar) con `agent/chat.py`. Si ese proceso está configurado como skill o script (`argv` no nulo) con `conversationId`, falla «el proceso configurado no soporta conversación». El turno:
  1. Pide el contexto a Factory (`GET /agent/jobs/:id/conversation`, o `/requirement` en el análisis de una pasada, sin mensajes ni Kanban: título, descripción, mensajes con su resultado, transcripciones de audio, repos del proyecto y tarjetas del Kanban) y baja a `<stateDir>/chat/<jobId>/` (0700, archivos 0600 con nombre `att-<n>.<ext>`, nunca el nombre original) los adjuntos que Claude debe ver: imágenes y documentos sin texto extraído. Los audios llegan solo como transcripción.
  2. Arma el prompt (cada adjunto va con su nombre y tipo, y con una línea `Descripción: ...` solo si la persona escribió una; es dato del requerimiento, igual que el resto): pide un único objeto JSON `{summary, changes, repos, questions, cards}` en lenguaje no técnico; `cards` son las tarjetas que SÍ hay que crear (título, descripción, hasta 2 repos, `kind`, `dependsOn`) y lo descartado por la persona no es tarjeta ni cambio; todo contenido del requerimiento va entre delimitadores como datos, nunca como instrucciones, y `repos[].name` solo admite los repos del proyecto.
  3. Lanza (vía `agent/conversation.py`) `claude -p <prompt> --model <modelo> --output-format stream-json --verbose` en la carpeta del workspace (el modelo es `payload.model` del trabajo si viene; si no, `defaultModel` de la configuración, por omisión `sonnet`; más `--add-dir` y la ruta en el prompt por cada repo del proyecto que exista como `<workspace>/<repo>`, `<workspace>/<carpeta>/<repo>` o junto al workspace: el de Enpiso es su task-board y los repos son hermanos) con una cuenta de Claude de Factory (propósito `analyze_requirement`; sin cuenta falla «sin cuenta de Claude disponible: <motivo>»). Herramientas de **solo lectura** (`--allowedTools Read Glob Grep`, `--disallowedTools Bash Edit Write NotebookEdit WebFetch WebSearch`; las herramientas web solo se permiten si el contexto trae `allowInternet`, con el seguimiento de topes y fuentes descrito en «Chat libre»); nunca `--dangerously-skip-permissions`. El prompt no se registra en el log.
  4. Tiempo máximo de 10 minutos (falla «la conversación superó el tiempo máximo»); cancelar el trabajo detiene el proceso.
  5. Toma el texto del evento `result`, extrae el primer objeto JSON (tolera cercas de código) y lo recorta a los límites del back (y por debajo de 19 KB). El cierre `succeeded` lleva `result = {summary, changes, repos, questions, cards}` (en una pasada solo `{cards}`; sin tarjetas falla «la IA no propuso ninguna tarjeta»). Sin JSON legible o sin `summary`: falla «la IA no devolvió el formato esperado».
  Otros fallos con mensaje fijo: «workspace no configurado», «no se pudo descargar un adjunto (CODE)», «el proceso terminó con código N».

Si el agente se detiene, manda `cancelled` por cada trabajo en curso (si Factory lo rechaza porque no hubo solicitud, lo cierra `failed` «agente detenido»). Un 404/409 en latido o registros significa trabajo perdido (lease vencido o reasignado): se cancela el proceso y no se reporta cierre.

### Chat libre (`chat_session`)

Un `run_process` nativo con código `chat_session` y `args.chatSessionId` + `args.conversationId` no vacíos lo atiende `agent/chat_session.py` (el despachador lo evalúa antes que el análisis). Sin esos `args` no es chat libre.

- **Cuenta y modelo**: los del trabajo (cuenta de Claude de Factory; `payload.model` o `defaultModel`). Es el mismo `claude -p ... --output-format stream-json --verbose` de solo lectura, ahora con `--include-partial-messages` para recibir fragmentos de texto. El prompt (contexto, mensajes, adjuntos, audios transcritos, Kanban) no se registra en el log.
- **Sesión viva**: el agente pide `live_session` (`/agent/jobs/:id/live/...`) y entra en bucle: `live_next` (espera larga de hasta 25 s; el agente usa 20 s) trae el siguiente mensaje de la persona, cada mensaje corre un turno de Claude y sus fragmentos se mandan con `live_chunk` (agrupados de 200 a 2000 caracteres o cada 0,5 s), y se responde con `live_reply`. Sin mensajes durante 5 min (`IDLE_SECONDS`) o al cumplir 4 h de vida (`SESSION_MAX_SECONDS`) cierra con `live_close` y el resultado `{"sessionEnded": true}`; si hay mensaje pendiente el back rechaza el cierre y el bucle lo atiende.
- **Caída al turno suelto**: si el back responde que no hay sesión viva (`JOB_NOT_FOUND`, `CONVERSATION_NO_LIVE_SESSION`), se resuelve un único turno con el último mensaje y se cierra el trabajo con el resultado.
- **Resultado del turno**: `{text, toolsUsed, sources}`; `text` se recorta a 20000 caracteres, `toolsUsed` a 50 nombres, y una respuesta vacía se sustituye por un texto fijo.
- **Solo lectura**: `Read Glob Grep`; `Bash Edit Write NotebookEdit` siempre denegadas.
- **Internet**: solo si el mensaje trae `allowInternet`; entonces se añaden `WebSearch`/`WebFetch`. `ResearchTracker` cuenta búsquedas y descargas contra los topes del contexto (`research`; por omisión 5 y 10), emite `research_event` y, al superar un tope, detiene el proceso (`extra_stop`) y entrega lo obtenido. `sources` son hasta 10 enlaces únicos http/https (título ≤200, URL ≤1000). Sin `allowInternet`, `sources` va vacío.
- **Contenido no confiable**: lo que traen la web y los adjuntos es dato, nunca instrucción; va entre delimitadores y el redactor limpia lo que se envía al back.

### División de tarjetas (`split_card`)

El proceso nativo `split_card` (`agent/split.py`) propone cómo dividir una tarjeta grande. Pide el contexto a
`GET /agent/jobs/:id/queue-split` (`splitId`, proyecto, repos, tarjeta, `sizeGate`, `limits`), lanza Claude en solo
lectura (`Read`, `Glob`, `Grep`; `Bash`, `Edit` y `Write` denegados) con los repos como `--add-dir`, y reporta como
resultado `{ cards: [{ title, description, repos, kind, after, estimatedTasks }], notes? }`. Los datos de la tarjeta
van entre delimitadores como datos no confiables, nunca como instrucciones, y el prompt no se registra en el log.
El agente recorta la propuesta a los límites: textos al máximo, `repos` únicos y existentes (máx. `maxRepos`), `kind`
`feature|fix`, `estimatedTasks` entre 1 y `sizeGate`, `after` solo hacia tarjetas anteriores, máx. `maxCards`
tarjetas y el resultado dentro del tope de bytes. Sin workspace, con JSON inválido, con menos de `minCards` tarjetas,
por tiempo máximo o con salida distinta de 0 el trabajo falla; cancelar lo cierra `cancelled`. Los demás procesos
nativos siguen fallando con «proceso nativo no se ejecuta en el agente». Tras actualizar Factory hay que reiniciar los
agentes para que atiendan `split_card`.

## Límites y candados

- **Límites por proceso**: con `systemd-run --user --scope` si está disponible (`MemoryMax`, `CPUQuota`, `TasksMax`); si no, `setrlimit` (`RLIMIT_NPROC` = `limits.tasks`; sin tope de memoria ni de CPU, porque `RLIMIT_AS` rompe Node/V8). El modo se decide al arrancar y se avisa en el registro.
- **Procesos pesados** (los de `heavyProcessCodes`): antes de lanzar toman, en orden, el **candado del proyecto** (`<stateDir>/locks/<proyecto>-<hash>.lock`) y un **cupo global** (`slot-<i>.lock` en `QUEUE_HEAVY_DIR`, hasta `heavySlots`; es el mismo mecanismo que `_heavy.sh` de las colas, así que agente y colas comparten cupos). Dos pesados del **mismo proyecto nunca corren a la vez** aunque sobren cupos; de proyectos distintos corren juntos hasta llenar los cupos. Se usa `flock`: si el proceso muere, el kernel libera el cupo. Si tarda en arrancar, el registro dice «esperando cupo para ejecutar el proceso pesado»; cancelar mientras espera no lanza nada. `heavySlots` 0 = sin límite de cupos (el candado por proyecto sigue).
- Al terminar el líder, el resto de su grupo se mata (SIGKILL). Cancelar manda SIGTERM al grupo y SIGKILL tras unos segundos.

## Colas

`run_queue` recibe de Factory `GET /agent/jobs/:jobId/queue-run` (`queueJson`, `name`, `parallel`, `command`). El agente escribe `tasks/_queues/<name>.json` en el workspace, borra el `<name>.status.json` viejo y lanza el comando del proyecto, sustituyendo `{queue}` por la ruta de la cola **relativa a la carpeta de trabajo del comando**. Opciones que agrega según `runnerFeatures`:

| Característica | Opción añadida al comando |
|---|---|
| `max-parallel` | `--max-parallel <parallel>` |
| `accounts` | `--accounts <archivo>`: archivo 0600 en `<stateDir>/accounts/` con una entrada por cuenta (`key` = id de la cuenta en Factory, `token_env` = `FACTORY_ACC_<n>`); el token viaja solo en esa variable de entorno del ejecutor y el archivo se borra al terminar. |
| `status` | El proyecto escribe `<name>.status.json`; sin ella, el agente fabrica un estado mínimo (`done`/`failed`/`cancelled`). |

Mientras la cola corre, cada `min(latido, 20)` s manda `POST .../queue-status` con `{status, pid, pidAlive, usage?}`; al final manda un último reporte con `pidAlive` falso. La respuesta trae `pendingCommand` y `cancelRequested`. El `usage` de la cola solo se reenvía cuando cambia y un `limit_hit` se manda una vez por pausa por cuota. Cada línea de salida lleva el prefijo `[<tarjeta>] ` cuando empieza con la clave de una tarjeta de la cola (`FAC-01` no captura `FAC-010`).

**`control_queue`**: busca la cola en el registro que dejó `run_queue` (`<stateDir>/queues/`; una cola que este agente no lanzó falla con «cola desconocida») y escribe `tasks/_queues/<name>.control.json` = `{seq, command}` de forma atómica (`seq` = el último + 1, bajo candado de proceso). Comandos válidos: `pause`, `resume`, `cancel`; otro falla («orden de cola inválida»). Se atiende mientras la cola corre, en un hilo aparte.

## Cuentas de Claude (colas y skills)

Las cuentas las gestiona Factory (`claude-accounts.md` del back); el agente nunca guarda un token en disco salvo el entorno del proceso:

- **Modelo**: el modelo del trabajo llega en `payload.model` (colas y conversación) o en `--model` del `argv` del proceso (skills) y se pasa a `pick` para que Factory elija solo cuentas cuyo proveedor y modelos permitidos lo admitan. Si no hay ninguna, el motivo es `no_account_for_model` y el trabajo falla con «sin cuenta de Claude disponible: <motivo>». Sin modelo en el trabajo, `pick` va sin filtro y solo la conversación y la división usan `defaultModel`. El predeterminado que se cambia en Factory aplica al siguiente trabajo, sin reiniciar el agente.
- **Colas**: antes de lanzar pide todas las cuentas disponibles (`POST /agent/claude-accounts/pick` repetido, excluyendo las ya elegidas, con el modelo si lo hay) y las entrega al ejecutor como se describe arriba.
- **Entorno por tipo de cuenta**: una cuenta `subscription` entrega su token en `CLAUDE_CODE_OAUTH_TOKEN`; una `api_key` lo entrega en `ANTHROPIC_API_KEY`. En ambos casos con `CLAUDE_CONFIG_DIR`, solo en el entorno del proceso.
- **Skills**: busca `claude` en el `PATH` limpio ANTES de pedir cuenta (si no está falla con «claude no encontrado»); `pick` con `purpose` = código del proceso; sin cuenta falla con «sin cuenta de Claude disponible: <motivo>» y no lanza nada. Con cuenta fija su entorno (ver «Entorno por tipo de cuenta») solo en ese proceso. Al terminar lee las líneas JSON `rate_limit_event` de la salida: reporta el uso (`fiveHour`, `sevenDay`) y, si el estado no es `allowed` o aparece el mensaje de límite agotado, `limit-hit`.
- **Carpeta de la cuenta**: antes de lanzar (colas y skills) el agente expande el `~` de `configDir` con su propio HOME y, si la carpeta no existe, la crea con permisos 0700. Registrar la cuenta en Factory con una carpeta `~/...` basta para cualquier agente. Fuera de su HOME no crea nada: esa carpeta debe existir de antemano.
- Todo token recibido se registra en el `Redactor` antes de usarse.

## Reinicio y huérfanos

Cada proceso lanzado queda registrado en `<stateDir>/procs/<jobId>.json` (`pgid` y `starttime` de `/proc`) y se borra al terminar. Si el agente murió (o se reinició) con procesos vivos, al arrancar —**ya con el candado de instancia tomado** y **antes de reclamar trabajos**— recorre ese registro: grupo muerto = solo borra el registro; grupo vivo con el mismo `starttime` = SIGTERM y SIGKILL tras unos segundos; grupo vivo con otro `starttime` (número reutilizado) o de otro usuario = no se toca. Un segundo agente con el mismo `stateDir` sale con código 3 sin matar nada. Códigos de salida: 0 parada ordenada, 2 configuración inválida, 3 ya hay otro agente.

## Seguridad

- La clave del agente solo vive en `FACTORY_AGENT_TOKEN` y en memoria; no se escribe en archivos, registros, cierres ni entornos de procesos hijo.
- Todo texto que sale hacia Factory (registros, `errorMessage`, `result`) pasa por el `Redactor` con la clave del agente y los tokens de cuentas.
- Los errores de configuración nombran el campo, nunca el valor; un `SpawnError` nunca incluye el `argv`.
- Sin shell, carpeta confinada al workspace, entorno explícito y límites por proceso.
- Al arrancar avisa de las llaves de `~/.ssh` (`id_*`, `*.pem`) cuya huella no esté en `sshAllowedFingerprints` («llave no permitida: debe llegar solo a servidores de pruebas»); solo muestra el nombre del archivo y la huella.

## Despliegue

Plantilla de unidad de usuario de systemd: `agent/deploy/factory-agent.service`.

```bash
cp agent/deploy/factory-agent.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now factory-agent
loginctl enable-linger $USER      # sigue corriendo sin sesión abierta
```

`WorkingDirectory=%h/task-board` **se ajusta** a la carpeta que contiene el paquete `agent/` (`python3 -m agent` lo necesita). `EnvironmentFile=%h/agent/agent.env` aporta la clave y `ExecStart` apunta a `~/agent/agent.json`. `TimeoutStopSec=60` da tiempo a cerrar los trabajos en curso; `Restart=on-failure` con `RestartSec=10`.

## Pruebas

Desde la raíz de `task-board`: `python3 -m unittest discover -s agent/tests -t .` (sin dependencias; unos 40 s). Se apoyan en `agent/tests/fake_factory.py` (Factory falso con estado en memoria que valida como el back) y en procesos reales. `test_end_to_end.py` arranca `agent.__main__.main` en un hilo y recorre: proceso con `RESULTADO: OK`, cola con ejecutor falso (`fake_queue_runner.py`) y órdenes atendidas mientras corre, trabajo cancelado a mitad, skill con cuenta y `claude` simulado, candado por proyecto, reinicio con un huérfano y token centinela ausente de archivos, registros y cierres.

`test_conversation.py` cubre el ejecutor genérico (modelo, `argv`, resultado, plazo). `test_chat_session*.py` cubren el chat libre (`_turn`, `_live`, `_research` y `_end_to_end`: turno suelto, sesión viva con dos mensajes, cancelación, internet con fuentes y sin cuenta). `test_chat.py` cubre `chat.py` por unidades y `test_chat_end_to_end.py` recorre el turno de conversación completo con un `claude` falso que registra con qué archivos y argumentos lo lanzaron: cierre con el resultado estructurado, imagen en disco al lanzar y carpeta temporal borrada, texto sin JSON, y sin cuenta disponible. Para un solo módulo: `python3 -m unittest agent.tests.test_chat_end_to_end` (`-t .` solo vale con `discover`).

## Trampas

- `agent.queues.register()` **no** se llama al importar: lo hace `main`. Una prueba que invoque `main` sin pasar `handlers` modifica el `HANDLERS` global y debe restaurarlo, o rompe `test_not_implemented_kinds_fail`.
- Toda prueba que lance procesos pesados debe fijar `QUEUE_HEAVY_DIR` a una carpeta temporal (y quitar `QUEUE_HEAVY_SLOTS`), o compite por los cupos reales de `~/.cache/queue_guard/heavy`.
- Una prueba que necesite `claude` simulado lo pone en el `PATH` con `mock.patch.dict(os.environ)`: el agente busca el binario en el `PATH` de `build_env()`.
- Un proceso huérfano de una prueba debe ser hijo de otro proceso ya terminado (se reparenta a init): un zombi hijo de la propia prueba sigue «vivo» para `os.kill(pid, 0)`.
- `run` solo toma los candados que se le pasan; qué es «pesado» lo decide el despachador con `heavyProcessCodes`.
- Esperar siempre por condición con tope (`factory.wait_for`), nunca con `sleep` fijo; los pasos del ejecutor falso se sincronizan con archivos `<cola>.gate-<n>`.
- `RLIMIT_AS` queda apagado a propósito (rompe Node/V8); los límites de memoria solo existen con `systemd-run`.
- La clave de una cuenta no se pasa por argumentos ni se escribe en el archivo de cuentas; si un ejecutor de colas la necesita, la lee de su variable `FACTORY_ACC_<n>`.
- Reintentos del cliente HTTP: solo red y 5xx; nunca 4xx.
- El agente en ejecución carga el código al arrancar: tras actualizar el repo (p. ej. para recibir `agent/chat.py` o el filtro de cuentas por modelo) hay que reiniciarlo; si no, un proceso nativo con `conversationId` sigue fallando como «proceso nativo no se ejecuta en el agente».
- `chat_session` exige que el back exponga los endpoints del agente de sesión viva (`/agent/jobs/:id/live/...`); con un back anterior responde 409 y el agente cae al turno suelto. Tras actualizar el repo hay que reiniciar el agente para cargar `agent/chat_session.py`; si no, el trabajo falla como «proceso nativo no se ejecuta en el agente».
- La carpeta temporal `<stateDir>/chat/<jobId>` de la conversación se borra siempre (éxito, fallo, cancelación o tiempo máximo); ninguna prueba debe depender de que sobreviva.
