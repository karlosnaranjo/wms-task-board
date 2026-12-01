# Helpers de API

> Subcomandos de `kanban_api.py` y endpoints. Parte del skill `kanban-orchestrator`: índice y preparación en `../SKILL.md`. Las menciones a otras secciones "más abajo/arriba" están en el archivo hermano de `references/` que corresponda a esa columna.

## Helpers de API

> `kanban_api.py` despacha cada subcomando por el conector de tablero (`board_connector`, por omisión `admin`, que es
> el comportamiento descrito aquí). Contrato y cómo agregar otro: `docs/conector-de-tablero.md`.

`.claude/skills/kanban-orchestrator/scripts/kanban_api.py` encapsula auth Bearer y los endpoints. Subcomandos:
`config`, `board`, `tags`, `cards`, `card <id>`, `card-comments <id>`, `requirement <id>`,
`comment-card <id> <msg> [parent_comment_id]`, `comment-req <id> <body>`, `move <card> <column>`,
`archive <card>`, `unarchive <card>` (endpoints `POST kanban/cards/{id}/archive`/`/unarchive`;
`cards` ya excluye por columna Liberado/Archivado — ver paso 1 — así que `archive` es solo para
sacar del board tarjetas que ya no aportan, no parte del flujo normal del barrido),
`tag-add <card> <tag>`, `tag-remove <card> <tag>`, `assign <card> <user_ids>`,
`checklist <card> <title>`, `checklist-item <checklist> <title>`,
`item-update <item> key=value...` — **sintaxis `key=value`, NUNCA flags `--campo`**:
`item-update 704 "title=TASK-1 — ... — READY FOR REVIEW — commit abc1234 — 100%" percent=100 is_done=true`.
Campos válidos: `title`, `percent`, `is_done`, `start_date`, `end_date`, `priority_id`,
`depends_on_item_id`, `position`, `assignee_ids`. El script valida la sintaxis y además
**verifica post-escritura** que el API aplicó los cambios (algunos admins responden 200 "Tarea
actualizada" aunque ignoren campos desconocidos — comportamiento real observado en el
mecanismo original: todas las tareas de un sprint quedaron sin marcar en un barrido).
`tag-add`/`tag-remove` también verifican en la respuesta que el tag quedó puesto/quitado
(exit ≠ 0 si no) — nunca reportar un tag o un item como actualizado sin que el comando haya
salido con exit 0.
`attach <card> <file> [titulo]`, `attachments <card>` (lista los
adjuntos con su id), `attach-delete <attachment_id>`, `attach-download <attachment_id>
<ruta_local>` (descarga los bytes crudos de un adjunto —
`GET kanban/card-attachments/{id}/open`, sin decodificar JSON — usado para leer el Excel de
QA Consultor en "Pruebas Erróneas"), `board-processes` (procesos asociados
al board con su `board_process_id`), `card-times <card> <CODIGO=horas>... [pct=<n>]` (upsert
de tiempos por proceso de la tarjeta — ver "Estimación de tiempos de la tarjeta"). Ver `--help`.

Para **reemplazar** un adjunto ya subido (ej. el QA Consultor regenerado): `attach` con el
nuevo archivo (mismo título) y luego `attach-delete` del id viejo — no existe update de
archivo. El consultor sigue el mismo patrón manualmente con el Excel de QA Consultor: borra
el adjunto anterior y sube el nuevo con el mismo título — nunca deja más de una versión
vigente.

`.claude/skills/kanban-orchestrator/scripts/plan_to_pdf.py <documento.md> [salida.pdf]`
convierte un `.md` del task-board a PDF con estilos (pandoc + weasyprint +
`templates/plan_pdf.css`). Usado hoy solo si `qa_docs.flags.qa_consultor_format` está en
`"pdf"` (rollback manual) o para el PDF del plan aprobado si ese otro flag se activa.

`qa_md_to_xlsx.py <QA_CONSULTOR.md> [salida.xlsx]` genera el Excel de 2 hojas de QA
Consultor (Resumen + Pruebas, ver paso 7 de "Sprint" arriba) — reemplaza a `plan_to_pdf.py`
para este documento por defecto en este proyecto. `qa_xlsx_read_fallas.py <QA_Consultor.xlsx>`
lee la Hoja "Pruebas" y devuelve en JSON las filas marcadas Falla/Error — usado en "Pruebas
Erróneas" (1a). Ambos requieren `openpyxl`/`Pillow`; si el host no las tiene, se corren en un
contenedor Python descartable (`docker` en PATH), nunca instalan nada de forma permanente.
`mmdc` para los diagramas Mermaid (compartido con `plan_to_pdf.py` vía `mermaid_render.py`)
sigue corriendo en el host, nunca en el contenedor.

**Marca/paleta en el Excel de QA Consultor**: `_qa_xlsx_builder.py` usa una paleta placeholder
neutra y, opcionalmente, un logotipo en `scripts/assets/` — ver los comentarios al inicio de
ese script para las constantes de color a reemplazar y la ruta del logo esperada. Reemplazar
ambos por la identidad visual real de este proyecto en cuanto exista (no viene incluida en
este port genérico).

**Plantillas de prompt de auditoría (Gate 1 / Gate 2)**:
`templates/plan_audit_prompt.md` y `templates/sprint_audit_prompt.md` son los prompts
autosuficientes que arman "Auditoría automática de plan (Gate 1)" y "Auditoría automática de
entrega (Gate 2)" para invocar `Agent` — ver esas secciones para cuándo y con qué placeholders
rellenarlos.

**Diagramas Mermaid en los PDFs**: los bloques ```` ```mermaid ```` de los `.md` se renderizan
como imagen (PNG) automáticamente — en el PDF se ve el diagrama, nunca el código fuente.
Requiere `@mermaid-js/mermaid-cli` instalado en la raíz del repo
(`PUPPETEER_SKIP_DOWNLOAD=true npm install`; ya está en `package.json`) y un Chromium local:
el script autodetecta el de Playwright, el de puppeteer o el del sistema, sin descargar nada.
Si el documento tiene diagramas y falta la herramienta, el script aborta con instrucciones
(no genera un PDF con código plano). Notas de autoría de diagramas: si el sistema no tiene
fuentes emoji, usar `✓`/`✗` (DejaVu) en lugar de `✅`/`❌`; en `flowchart` con subgrafos,
declarar `direction LR` dentro de cada subgraph y encadenarlos con `A ~~~ B` para que queden
horizontales y en orden.

**Hilos de error**: `comment-card <card> "<mensaje>" <parent_comment_id>` crea una respuesta
anidada bajo ese comentario raíz (confirmar contra el admin real de este proyecto que el
campo `parent_comment_id` indenta correctamente la respuesta). Sin el tercer argumento, crea
un comentario raíz nuevo. Misma mecánica de comentario raíz + `parent_comment_id` para los
**hilos de pregunta** (tag `incompleto`, marcador `### PREGUNTA #<n>`) — ver sección Backlog —
y para los **hilos de defectos de QA** (columna Pruebas Erróneas, marcador `### ERROR-QA #<n>`)
— ver esa sección.

**Diferencia de campos importante**: comentarios de tarjeta usan `message`; comentarios de
requerimiento usan `body`.

**Worktrees de Sprint (requiere `sprint_execution.flags.enabled=true` en
`config.local.json`, apagado por defecto en este proyecto)**:
- `.claude/skills/kanban-orchestrator/scripts/sprint_config.py config|wtroot|repo-path
  <repo>|max-parallel` — helper de configuración; aborta (exit 9) si `flags.enabled` no es
  `true`.
- `.claude/skills/kanban-orchestrator/scripts/create_worktree.sh <repo>
  <ID-DEL-PLAN>-<slug> [<base_ref>]` — crea, resume o reabre el worktree dedicado de una
  tarjeta para un repo (idempotente en los tres casos, nunca destruye trabajo en curso).
  `<base_ref>` por defecto `origin/main`; pasar explícitamente `origin/master` (u otro)
  si algún repo real tiene otra rama base — se ignora si la rama ya existe. Imprime
  `RESULT repo=... worktree=... branch=... sha=... status=created|existing|reopened`:
  - `created` — la rama no existía; se crea nueva desde `<base_ref>`.
  - `existing` — el worktree ya estaba activo en esa ruta con esa rama (resumiendo un
    barrido anterior); no se toca nada.
  - `reopened` — la rama ya existe (el Sprint ya la creó y pusheó, y su worktree original
    se borró) pero no tiene worktree activo; se adjunta un worktree nuevo a esa rama
    existente **sin volver a crearla** (nunca usa `-b`, no perdería el historial ya
    pusheado). Es el camino que usa la corrección de hilos de error cuando el checkout
    compartido no sirve (ver esa sección).
- `.claude/skills/kanban-orchestrator/scripts/finish_worktree.sh <repo>
  <ID-DEL-PLAN>-<slug>` — cierre normal de un worktree: pushea la rama a origin
  (`git push -u origin feature/<ID-DEL-PLAN>-<slug>`, normal, nunca force) y lo borra en el
  mismo paso (delega en `remove_worktree.sh`, cuyo guard ya queda satisfecho porque el
  push que acaba de correr deja el HEAD local igual al de origin). Usado al terminar la
  ejecución automática del Sprint (paso 5 de esa sección) y tras cualquier corrección de
  hilo de error hecha en un worktree reabierto.
- `.claude/skills/kanban-orchestrator/scripts/worktree_status.sh <ID-DEL-PLAN>-<slug>
  | --all` — reporta rama, HEAD, si está sucio y si ya está pusheado, sin modificar nada.
- `.claude/skills/kanban-orchestrator/scripts/remove_worktree.sh <ID-DEL-PLAN>-<slug>
  [--repo <repo>] [--force]` — borra el/los worktree(s) de una tarjeta. Sin `--force`,
  rechaza (exit 4) si queda algo sucio o sin pushear — nunca destruye trabajo no respaldado
  sin confirmación humana explícita. Con el flujo de `finish_worktree.sh` en uso normal, un
  worktree debería vivir solo mientras dura la ejecución automática (Sprint) o una
  corrección puntual de hilo de error — si `cleanup_worktrees.sh`/`--status` muestra uno
  más viejo que eso, es señal de un barrido interrumpido a medias (crash, corte), no de
  uso normal; revisar antes de borrarlo.
- `.claude/skills/kanban-orchestrator/scripts/cleanup_worktrees.sh` — saneamiento
  global (auto-saneamiento al inicio de cada barrido, mismo espíritu que el saneamiento del
  skill de liberación de versión): hace `git worktree prune` en cada
  repo tocado y reporta el estado de todos los worktrees vivos (delega en
  `worktree_status.sh --all`). Nunca borra nada por su cuenta — solo informa para que el
  barrido decida qué borrar con `remove_worktree.sh`.

**Scripts reusados del skill `deploy-test`**: la sección "Por Probar" llama a
`.claude/skills/deploy-test/scripts/{deploy_config.py,check_repo.sh,rebuild_develop.sh,sync_server.sh}`
sin pasar por ese skill como flujo interactivo — son los mismos scripts, invocados
directamente con los argumentos que exige ese camino automático (ver esa sección). Nunca
reinsertes datos de prueba desde el barrido.
