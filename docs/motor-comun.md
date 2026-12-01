# Motor común del orquestador

El orquestador (skills, scripts, agentes y docs de flujo) es un **motor** compartido por varios task-boards.
Cada proyecto lo consume desde una fuente y solo añade lo suyo.

## Dónde vive

El motor se edita y versiona en el task-board de Factory. Un consumidor lo toma de esa **fuente**:

- una **carpeta** local con su `engine-manifest.json` (por ejemplo otro checkout del task-board de Factory), o
- una **URL git** (contiene `://` o empieza por `git@`, y no es una carpeta existente): se hace un clon superficial
  temporal (`git clone --depth 1`, con `--ref` como rama o tag) que se borra al terminar.

## Qué es motor y qué es del proyecto (`engine-manifest.json`)

En la raíz de la fuente: `schema_version`, `engine_version` y tres listas de globs
(`**/` = cero o más carpetas; `*` no cruza `/`).

- `include`: archivos del motor (`.claude/skills/**`, `tasks/_scripts/**`, `workspace/.claude/**`,
  `docs/flujo-*.md`, `docs/ejecucion-por-cola.md`, `docs/conector-*.md`, `docs/errores-qa-archivo.md`,
  `docs/perfil-de-proyecto.md`, `docs/motor-comun.md`).
- `exclude`: se descarta aunque case con `include` (`tasks/_scripts/bases/**`, `__pycache__`, `*.pyc`,
  `test_baseline_*.py`).
- `project_owned`: lo que es del proyecto y el motor nunca toca (`config.local.json`, `project-profile.json`,
  `CLAUDE.md`, `DECISIONS.md`, `REPOS.md`, `plan/**`, `board/**`, `qa/**`, `docs/perfiles/**`, `agent/**`, ...).
  Una entrada admite excepciones: `"tasks/*/** salvo tasks/_scripts/**"`.

Inspección: `python3 .claude/skills/kanban-orchestrator/scripts/engine_manifest.py --root R list|hashes|validate`
(`validate` sale con 2 si hay error o solapes entre motor y `project_owned`).

## `engine-lock.json`

Lo escribe el consumidor en su raíz: `schema_version`, `engine_version`, `source` (sin credenciales; una carpeta
se guarda como ruta absoluta) y `files` (ruta → sha256 del archivo local). Es la referencia de «lo último que se
sincronizó». Se versiona en el repo del consumidor. Sin `--source`, los comandos usan la fuente guardada.

## Uso de `engine_sync.py`

```
python3 .claude/skills/kanban-orchestrator/scripts/engine_sync.py [--root R] [--source S] [--ref X] <comando>
```

`--root` por omisión es la raíz del task-board que contiene el script. Salida: una línea `ESTADO ruta` por archivo.
Códigos de salida: 0 limpio, 1 hay diferencias u omitidos, 2 error (fuente inexistente o sin manifiesto válido,
clon fallido, `engine-lock.json` inválido, falta `--source` sin fuente guardada).

### `status`

Compara los archivos del motor de la fuente con los locales. No escribe nada.

| Estado | Significado |
|---|---|
| `OK` | El archivo local es idéntico al de la fuente. |
| `ADDED` | Está en la fuente, no existe local y no estaba en el bloqueo (archivo nuevo del motor). |
| `MISSING` | Está en la fuente y en el bloqueo, pero se borró localmente. |
| `CHANGED` | Local distinto de la fuente y sin edición local (igual al bloqueo, o sin bloqueo): la fuente avanzó. |
| `LOCAL_EDIT` | Local distinto de la fuente **y** distinto del hash del bloqueo: alguien lo editó en el consumidor. |
| `REMOVED` | Estaba en el bloqueo y ya no está en la fuente (el motor lo retiró). |

Sin bloqueo, ningún archivo puede ser `LOCAL_EDIT` ni `MISSING`: los distintos salen `CHANGED` y los ausentes `ADDED`.

```
$ engine_sync.py --source ../factory/task-board status
OK tasks/_scripts/kanban_api.py
CHANGED docs/conector-archivos.md
LOCAL_EDIT tasks/_scripts/run_queue.py
ADDED docs/motor-comun.md
REMOVED docs/viejo.md
```

### `sync`

Sin `--apply` es simulación (no escribe nada); con `--apply` copia y actualiza el bloqueo.

| Salida (simulación / aplicado) | Cuándo |
|---|---|
| `WOULD_COPY` / `COPIED` | `ADDED`, `MISSING`, `CHANGED`, o `LOCAL_EDIT` con `--force` (conserva el modo de permisos). |
| `WOULD_SKIP` / `SKIPPED_LOCAL_EDIT` | `LOCAL_EDIT` sin `--force`: no se pisa; el comando sale con 1. |
| `WOULD_PRUNE` / `PRUNED` | `REMOVED` y solo con `--prune`: borra el local y lo quita del bloqueo. Sin `--prune` los `REMOVED` se ignoran. |

Los `OK` no imprimen nada. Con `--apply` el bloqueo se reescribe con la versión de la fuente, conservando los
hashes de lo omitido (así una edición local sigue detectándose en la siguiente corrida).

```
$ engine_sync.py sync                 # simula
WOULD_COPY docs/conector-archivos.md
WOULD_SKIP tasks/_scripts/run_queue.py
$ engine_sync.py sync --apply
COPIED docs/conector-archivos.md
SKIPPED_LOCAL_EDIT tasks/_scripts/run_queue.py
$ engine_sync.py sync --apply --force --prune
```

### `lock`

Registra el estado actual como línea base sin copiar nada: calcula el sha256 local de cada archivo del motor que
exista (los ausentes no se registran) y escribe `engine-lock.json`.

```
$ engine_sync.py --source ../factory/task-board lock
LOCKED 134 archivos (versión 1.0.0)
```

## Protección de ediciones locales

`sync` nunca sobrescribe un archivo `LOCAL_EDIT` salvo con `--force`. Solo se detecta contra el bloqueo: sin él no
hay forma de distinguir una edición local de una actualización de la fuente. Rutas con `..`, absolutas o que salen
de la raíz (por enlaces) se rechazan con error.

## Regla de oro

**Lo específico de un proyecto va en su perfil (`project-profile.json`, ver `docs/perfil-de-proyecto.md`) o en
archivos `project_owned`, nunca dentro del motor.** Editar un archivo del motor en el consumidor genera
`LOCAL_EDIT` y se pierde o bloquea la siguiente sincronización.

## Cómo mejorar el motor

Se edita **en su casa** (task-board de Factory), con su prueba, y se sube `engine_version` en el manifiesto si
cambia el comportamiento. Los consumidores corren `sync` (primero simulación, luego `--apply`). Los archivos nuevos
del motor deben quedar cubiertos por `include`; si se retira uno, los consumidores lo limpian con `--prune`.

## Migrar un proyecto existente

1. Asegurar que el proyecto no tiene ediciones propias en archivos del motor (o llevarlas a su perfil).
2. `engine_sync.py --source <fuente> lock`: registra el estado actual como línea base.
3. `engine_sync.py status`: lo que salga `CHANGED` o `ADDED` es lo que la fuente tiene de más; `LOCAL_EDIT` no
   puede aparecer justo tras el `lock`.
4. `engine_sync.py sync` y, si es correcto, `sync --apply`.
5. Versionar `engine-lock.json` en el repo del proyecto.
