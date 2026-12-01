# Perfil de proyecto

El perfil describe cómo es un proyecto (tablero, columnas, ramas, entornos, versión, reglas de stack) en un
archivo versionado, para que el mismo orquestador sirva a varios proyectos. Hoy se **lee, valida y muestra**;
el motor lo consume solo en parte (ver «Qué aún no consume el motor»).

## Ubicación

- `project-profile.json` en la raíz del repo (el de Factory ya está en git).
- Override: variable de entorno `KANBAN_PROFILE` con la ruta de otro archivo.
- Sin archivo, o con un perfil `{}` sin campos, todo se comporta como antes.
- Módulo: `.claude/skills/kanban-orchestrator/scripts/project_profile.py` (`load_profile`, `validate_profile`,
  `effective_config`, `profile_path`, `ProfileError`).

## Esquema

Toda clave no listada es un error («clave desconocida»). Solo `schema_version` y `project.key` son obligatorios.

| Campo | Valores |
|---|---|
| `schema_version` | Entero `1` (obligatorio). |
| `project.key` | Cadena no vacía (obligatorio). `project.name`: cadena no vacía, opcional. |
| `board.connector` | `admin` o `files`. |
| `board.files.dir` | Cadena no vacía: carpeta del tablero en archivos. |
| `board.admin.board_id` | Entero o cadena. |
| `board.admin.columns` | Objeto columna lógica → id de columna (puede ser `null`, p. ej. `archivado`). |
| `board.admin.tags` | Objeto etiqueta lógica → id. |
| `stages.used` | Lista de columnas lógicas usadas: `backlog`, `sprint`, `en_desarrollo`, `por_probar`, `pruebas_erroneas`, `pruebas_ok`, `liberado`, `archivado`. |
| `stages.names` | Objeto columna lógica (las mismas ocho) → nombre visible, cadena no vacía. |
| `branches.main`, `branches.integration` | Cadenas no vacías (ramas principal e integración). |
| `environments.test`, `environments.production` | `null` (sin entorno) u objeto con `server` y `deploy_command` (cadenas no vacías) y, opcionales: `ssh` (`host`, `user`, `ssh_key`, `remote_path`, las cuatro obligatorias si se declara), `deployable_repos` (objeto repo → `{server_dir, runtime_source?}`, al menos uno) y `checks` (lista de comandos de comprobación posteriores al despliegue). |
| `release.delete_merged_branches` | Booleano. |
| `release.version_mode` | `unified` o `per_repo`. |
| `release.tag_prefix` | Cadena (puede ser vacía). |
| `stack.test_command`, `stack.naming`, `stack.docs` | Cadenas no vacías. |
| `stack.rules` | Lista de cadenas no vacías. |
| `extra` | Libre: no se valida. |

## Relación con `config.local.json`

- Los **secretos** (token, URL con credenciales) viven solo en `config.local.json`; nunca en el perfil.
- El perfil se **encima** a la config (`effective_config`, copia: no modifica la original): `board.connector` →
  `board_connector`; `board.files.dir` → `board_files.dir`; `board.admin.{board_id,columns,tags}` → claves
  homónimas (`columns` y `tags` se sustituyen enteros); `branches.main/integration` y `release.tag_prefix` →
  `liberar_version.{main_branch,develop_branch,tag_prefix}`.
- Lo que el perfil no declara conserva el valor de `config.local.json` o el comportamiento actual.
- Lo específico de un proyecto va aquí o en archivos `project_owned`, nunca dentro del motor compartido: ver `docs/motor-comun.md`.

## Mensajes de error

`validate_profile` devuelve una línea por error con el formato `<ruta.del.campo>: <motivo>`, por ejemplo
`release.version_mode: valor no permitido (válidos: unified, per_repo)` o `stages.used[1]: columna desconocida 'x'`.
Un JSON ilegible o que no es objeto lanza `ProfileError` con la ruta del archivo.

## Comandos

```bash
python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py profile show      # imprime el perfil
python3 .claude/skills/kanban-orchestrator/scripts/kanban_api.py profile validate  # lista errores
```

No usan token ni red. Sin perfil: mensaje informativo y salida 0. Perfil con errores: una línea por error y
salida 2.

## Perfiles de partida

- `project-profile.json` (raíz): Factory, con los ids del tablero 2; equivale a la config actual.
- `docs/perfiles/enpiso.json` y `docs/perfiles/once.json`: plantillas para esos proyectos. `once.json` no trae
  `board.admin`: hay que copiar los ids desde su `config.local.json`.
- Para un proyecto nuevo, copiar una plantilla a `project-profile.json` y validarla.

## Qué aún no consume el motor

`effective_config` aplica el perfil, pero todavía no lo llama el orquestador: `stack` y `extra` no cambian
ningún comportamiento.

## Quién consume `environments.production`

El skill `.claude/skills/deploy-production/` (nunca la liberación). `scripts/prod_config.py`
(`status|config|repos|checks|server`) lee el perfil y `scripts/deploy_production.sh [--confirmed] <server_dir>`
despliega un repo.

- **Precedencia:** perfil → sin configuración. No hay configuración de respaldo.
- **Omitido:** `production: null` (o ausente) ⇒ `status` imprime `skipped`, el despliegue sale con exit 3 y el
  proyecto libera solo con git. Perfil inválido ⇒ exit 1; ilegible ⇒ exit 2.
- **Servidor distinto al de pruebas:** se lee solo `environments.production`, nunca `environments.test`.
- **Confirmación:** sin `--confirmed` el script se niega (exit 5, `CONFIRMATION_REQUIRED`). El skill la pide
  de forma explícita y en modo desatendido no despliega.
- **Reversa:** si fallan las `checks`, vuelve a la versión previa (exit 4, `rolled_back`); si la reversa
  también falla, exit 6 (`rollback_failed`) y se avisa con urgencia.

## Quién consume `release.*`

`release.delete_merged_branches` y `release.version_mode` los resuelve
`.claude/skills/release-version/scripts/release_settings.py` (`resolve`; CLI `show|delete-branches|version-mode`,
exit 2 si el perfil es ilegible). Precedencia: perfil → valor por omisión.

- `version_mode` (por omisión `unified`): `release_config.py` lo expone (`version_mode`, subcomando `settings`).
  En `unified` se exige un grupo único de repos y back y front llevan la misma versión; en `per_repo` no se exige
  grupo único y `check_versions.py` imprime `RESULT status=ok mode=per_repo` sin comparar versiones.
- `delete_merged_branches` (por omisión `false`): lo consume `delete_merged_branches.sh [--dry-run] <rama...>`, que
  borra en origin solo ramas ya fusionadas en `main` (salidas `BRANCH_DELETED`, `BRANCH_KEPT`, `WOULD_DELETE` o
  `BRANCH_DELETE skipped` si está en `false`).
- `release.tag_prefix` lo sigue leyendo `effective_config` como antes.
- Para pruebas, `RELEASE_CONFIG_PATH` y `RELEASE_SERVICES_ROOT` aíslan el perfil y la raíz de los repos.

## Quién consume `environments.test`

`deploy_config.py` (skill `deploy-test`) resuelve la configuración del despliegue a pruebas con esta
precedencia: perfil (`environments.test` con `ssh` y `deployable_repos`) → bloque `deploy_pruebas` de
`config.local.json` → omitido. Si `environments.test` es `null` y no hay `deploy_pruebas`, el despliegue se
**omite**: `deploy_config.py` sale con exit 3 y `status` imprime `skipped`. Si nada está configurado y el
perfil no declara `test: null`, sigue el rechazo de antes (exit 1). Los `checks` se ejecutan por SSH tras
sincronizar el servidor; si alguno falla, `sync_server.sh` termina con exit 4 (`status=checks_failed`).

## Quién consume etapas y rama de integración

`stages` y `branches` los lee `.claude/skills/kanban-orchestrator/scripts/project_stages.py`
(`used_stages`, `stage_name`, `integration_branch`, `main_branch`; CLI `integration-branch|main-branch|stages`,
exit 2 si el perfil es ilegible):

- Scripts de `deploy-test` (`rebuild_develop.sh`, `sync_server.sh`, `check_repo.sh`): la rama de integración sale de
  `branches.integration`; el backup se llama `<rama>-backup-<fecha>`.
- `kanban_api.py profile stages` imprime `clave<TAB>nombre`; `profile branches` imprime `main=<rama>` e
  `integration=<rama>`. No usan token ni red.
- Valores por omisión (sin perfil o sin esas claves): ocho etapas con sus nombres de Factory, `main` y `develop`.
- El motor accede a `columns` directamente: no valida esas claves contra las etapas usadas.
- Las etapas del runner de colas (`run_queue.py`) son aparte y no salen del perfil.

## Trampas

- `effective_config` sustituye `columns` y `tags` completos: se pierde su `_comment`; declara todas las columnas.
- Las claves de `columns`/`tags` no se validan contra `stages`; mantenerlas coherentes a mano.
- `branches.integration` solo la usan los scripts de `deploy-test`; el texto del skill sigue hablando de `develop`, que es el valor por omisión.
- `KANBAN_PROFILE` gana siempre sobre el archivo de la raíz, aunque este exista.
