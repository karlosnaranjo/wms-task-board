# Receta de alta de un proyecto nuevo

## Qué es y cuándo usarla

Es el procedimiento ordenado para incorporar un proyecto a Factory (repos, task-board con perfil, servidores,
agente, Kanban). Se usa cada vez que aparece un proyecto nuevo (ONCE, Paco, WMS…). El generador
`new_project.py` automatiza el esqueleto del task-board; el resto son pasos manuales con responsable.

## El comando

```bash
python3 .claude/skills/kanban-orchestrator/scripts/new_project.py --dest <carpeta> --key <clave> \
  [--name <nombre>] [--connector files|admin] [--repos <lista>] \
  [--integration-branch develop] [--main-branch main] \
  [--version-mode unified|per_repo] [--tag-prefix v] \
  [--engine-source <ruta-o-url>] [--engine-ref <ref>]
```

- Crea en `--dest`: `project-profile.json`, `REPOS.md`, `CLAUDE.md` (enlaza esta guía), `DECISIONS.md`,
  `RISKS.md`, `BLOCKED_TASKS.md`, `.gitignore`, `.gitkeep` y carpetas (`board/`, `plan/`, `tasks/`, `qa/`).
- Nunca pisa una carpeta con contenido: si `--dest` existe y no está vacía, falla sin escribir nada.
- Con `--engine-source` (y `--engine-ref`) copia el motor común vía `engine_sync.py sync --apply`; si falla,
  devuelve su código de salida y deja el esqueleto. Sin fuente imprime la línea `NEXT engine_sync.py ...`.
- Siempre imprime 8 líneas `TODO-MANUAL n. ...`, una por paso de la lista de abajo.
- Salida: 0 si todo bien; 2 en errores de uso o validación (clave inválida, destino con contenido…).

## Los 8 pasos

| # | Paso | Responsable |
|---|---|---|
| 1 | Crear los repos del proyecto (back, front…) con su rama de integración y su rama principal. | Humano |
| 2 | Crear el task-board con `new_project.py` y revisar el perfil. Ver [perfil de proyecto](perfil-de-proyecto.md) y [motor común](motor-comun.md). | Generador + humano |
| 3 | Preparar el servidor de trabajo (clones de los repos, usuario, credenciales). Ver `docs/infraestructura-luna.md` del task-board de Factory (usuarios `dev-base` y `test-*`). | Humano |
| 4 | Preparar el servidor de pruebas y declararlo en `environments.test` del perfil. Ver `docs/infraestructura-luna.md` del task-board de Factory (usuarios `dev-base` y `test-*`). | Humano |
| 5 | Dejar listo el agente de trabajo del proyecto. Ver [agente de trabajo](agente-de-trabajo.md). | Humano |
| 6 | Cargar datos de prueba que permitan validar tarjetas. | Humano |
| 7 | Conectar el Kanban (`files` o `admin`). Ver [conector de archivos](conector-archivos.md) y [conector de tablero](conector-de-tablero.md). | Humano |
| 8 | Recorrer una tarjeta real de principio a fin (análisis, plan, desarrollo, pruebas, liberación). | Orquestador + humano |

**Cada alta cierra con una tarjeta real recorrida**: sin ese paso el alta no se da por terminada.

## Perfil mínimo

```json
{
  "schema_version": 1,
  "project": { "key": "demo", "name": "Demo" },
  "board": { "connector": "files", "files": { "dir": "board" } },
  "stages": { "used": ["backlog", "sprint", "en_desarrollo", "por_probar",
                       "pruebas_erroneas", "pruebas_ok", "liberado", "archivado"] },
  "branches": { "main": "main", "integration": "develop" },
  "environments": { "test": null, "production": null },
  "release": { "delete_merged_branches": false, "version_mode": "unified", "tag_prefix": "v" }
}
```

Validar con `kanban_api.py profile validate`. Al completar el paso 4, `environments.test` deja de ser `null`.

## Orden de alta

1. Factory sobre sí mismo (ya existe).
2. ONCE.
3. Paco.
4. WMS.

### WMS desde cero

- Crear los repos back y front y su propio task-board con perfil (pasos 1 y 2).
- La primera tarea de cada repo es crear su `CLAUDE.md` índice y su carpeta `docs/`.
- Luego conectar su Kanban (paso 7) y llevar tarjetas por el ciclo normal: análisis y plan primero, sin código
  antes del plan aprobado.
- El stack y las reglas del proyecto se registran en su perfil al analizar la primera tarjeta.

### Paco

El despliegue a pruebas queda pendiente del acceso SSH a Kreaserver. Mientras tanto el ciclo corre hasta
desarrollo y liberación.
