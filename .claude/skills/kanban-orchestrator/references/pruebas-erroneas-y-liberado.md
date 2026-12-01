# Pruebas Erróneas y Liberado

> Corrección automática de defectos de QA y regla de la columna Liberado. Parte del skill `kanban-orchestrator`: índice y preparación en `../SKILL.md`. Las menciones a otras secciones "más abajo/arriba" están en el archivo hermano de `references/` que corresponda a esa columna.

### Pruebas Erróneas (config.columns.pruebas_erroneas)

Una tarjeta llega aquí de dos formas: **(a)** el propio paso "Por Probar" la movió aquí por
un fallo de merge/sync (paso 7 de esa sección, sin tag `release`) — es corrección manual,
no actuar; o **(b)** el despliegue automático sí tuvo éxito (tag `release` puesto, comentario
`### DEPLOY-OK`) y el equipo de QA, tras probarlo en un entorno de pruebas, encontró defectos
que documentó como comentarios (y opcionalmente adjuntos de evidencia) antes de mover la
tarjeta aquí a mano. Este apartado cubre **(b)**: la corrección automática de esos defectos —
mismo espíritu que "Seguimiento de hilos de error" de "En Desarrollo" (mismo mecanismo de
hilo `Corregir`/`Corregido`/`No Corregido`), adaptado a texto libre de QA en vez de
marcadores que genera el propio bot.

**1. Identificar defectos nuevos — dos fuentes, procesadas siempre las dos:**

Si existe `qa/<carpeta>/errores.md` (o la tarjeta usa el conector `files`), los errores abiertos se
leen con `kanban_api.py qa-errors list <carpeta>` y, al corregirlos, se marcan con `qa-errors set-status
<carpeta> <n> corregido` (ver `docs/errores-qa-archivo.md`). El resto del procedimiento (Excel y
comentarios) queda igual como respaldo.

**1a. Origen Excel — QA Consultor, sin gate `Corregir`:**
- Localizar entre los `attachments <card>` el adjunto vigente por título:
  `title == "QA Consultor"` (convención fija) o
  `title.startswith("QA Consultor —")` (compatibilidad con títulos históricos que
  todavía traen tarjetas cerradas antes de esta convención). Si hay más de uno que
  matchea, tomar el de `created_at` más reciente. Si no existe ninguno, o el que hay es
  `.pdf` (tarjeta que sigue en el flag `pdf`, o migración pendiente), saltar este apartado
  — sigue funcionando solo con 1b.
- Descargarlo (`kanban_api.py attach-download <attachment_id> <ruta_temporal>`) y extraer
  las filas Falla/Error de la Hoja "Pruebas"
  (`qa_xlsx_read_fallas.py <ruta_temporal>` → JSON con `numero`, `prueba`, `ruta`,
  `resultado`, `comentarios`, etc.).
- Por cada fila Falla/Error (identificada por su número `#`, estable entre versiones —
  asumiendo que el consultor no reordena ni borra filas): buscar entre los comentarios de
  la tarjeta un hilo raíz `### ERROR-QA #<n>` cuya segunda línea sea
  `Fuente: QA Consultor (adjunto #<id>, fila <numero>)` para ese mismo `numero`.
  - Ya existe un hilo con el **mismo** `<id>` de adjunto (esta versión exacta ya se
    procesó) → no crear otro; si quedó a medias por un corte de barrido, retomar la
    corrección del punto 2, no crear un hilo nuevo.
  - No existe ningún hilo para esa fila → primera vez que se ve: crear el hilo (ver
    formato abajo) y corregir de inmediato en el punto 2 — **sin esperar ningún
    `Corregir`**.
  - Existe un hilo con `<id>` **distinto** (versión anterior del archivo) y su última
    respuesta del agente fue `Corregido` → la fila reapareció en una versión nueva del
    Excel: crear un hilo NUEVO (`### ERROR-QA #<n+1>`, citando que reabre el hallazgo de
    `### ERROR-QA #<n>`) y corregir.
  - Existe un hilo con `<id>` distinto y su última respuesta fue `No Corregido` → la nueva
    versión del archivo sigue marcando Falla en esa fila: es en sí misma la señal humana
    de "seguí intentando" (alguien volvió a subir el archivo) — crear un hilo nuevo
    referenciando el anterior y corregir.
  - **Escape manual**: si un hilo Excel-origin quedó en `No Corregido` y la última
    respuesta del hilo (de cualquier autor) es exactamente la palabra `Corregir`
    (case-insensitive, ignorando espacios) — aunque no haya versión nueva del Excel —
    reintentar igual en este barrido (mismo detector que usa el gate legacy de 1b, sin
    código adicional).
  - Formato del comentario raíz nuevo: primera línea `### ERROR-QA #<n>` (mismo contador
    local a la tarjeta que comparte con los hilos de 1b), segunda línea
    `Fuente: QA Consultor (adjunto #<attachment_id>, fila <numero>)`, y el resto citando
    Prueba/Ruta del menú/Comentarios de esa fila — autosuficiente, listo para que
    cualquier IA/desarrollador lo tome sin contexto adicional.

**1b. Origen comentarios (legacy, con gate `Corregir` — compatibilidad con tarjetas previas
a la convención del Excel, el consultor ya no escribe defectos así):**
- `card-comments <id>` y ubicar el comentario raíz `### DEPLOY-OK` más reciente como punto
  de corte (si la tarjeta es previa a esta convención y no tiene ese marcador, usar el
  último comentario de cierre de despliegue —el que trae los SHA de la rama de integración—
  como corte equivalente).
- Tomar los comentarios posteriores a ese corte que **no** sean ya un hilo
  `### ERROR-QA #<n>` de un barrido anterior. Leer también los adjuntos nuevos de la
  tarjeta (`attachments <card>`), descartando por título los ya conocidos del propio bot —
  actuales (`QA Consultor`) e históricos de tarjetas cerradas antes de esa convención
  ("Plan aprobado — ...", `QA_TECNICO`, `QA_CONSULTOR`) — solo interesa evidencia de
  defectos, no la documentación de QA/plan que ya traía la tarjeta.
- Con ese material, identificar los defectos **distintos** que describe QA (un comentario
  puede mezclar varios). Por cada uno, publicar un comentario raíz nuevo (`comment-card`,
  campo `message`) cuya primera línea sea `### ERROR-QA #<n>` (mismo contador local a la
  tarjeta que comparte con los hilos de 1a) citando el comentario original de QA (autor,
  fecha, cita textual) y describiendo el defecto en términos autosuficientes (repo
  probable, síntoma, evidencia adjunta si la hay).

**2. Corregir:**
- **Hilos de origen Excel (1a)**: se corrigen **en el mismo barrido en que se crean, sin
  esperar ningún `Corregir`**. Resolver tarjeta ↔ rama igual que en "Por Probar" (buscar en
  `plan/completed/*.md` la línea `Kanban card: <id>` y su `Branch:`). Mismo criterio de
  dónde trabajar: revisar el checkout compartido del repo
  (`git rev-parse --abbrev-ref HEAD` + `git status --porcelain`) — si ya está en esa rama y
  limpio, corregir directamente ahí y pushear de inmediato, sin worktree; si no, reabrir un
  worktree temporal sobre la rama existente (`create_worktree.sh`, modo "reopen" — nunca
  `-b`), corregir ahí, pushear con `finish_worktree.sh` y borrar el worktree al terminar.
- **Hilos de origen comentarios (1b)**: sin cambios respecto a siempre —
  1. Por cada hilo sin `Corregido`/`No Corregido` del agente como última respuesta: mirar
     la respuesta más reciente del hilo por `created_at`, sin importar quién la escribió.
     Si es exactamente la palabra `Corregir` (case-insensitive, ignorando espacios) →
     proceder. Cualquier otra cosa (o ninguna respuesta) → no tocar ese hilo en este
     barrido.
  2. Resolver tarjeta ↔ rama y dónde trabajar con el mismo criterio de arriba.
- En ambos casos: **nunca tocar el servidor ni correr ningún script de despliegue a
  pruebas** — esta corrección es exclusivamente local a la rama; el redeploy real queda
  para el punto 3 de "Cierre" abajo. Verificar con la validación dirigida del repo afectado
  (mismo comando de "Validación dirigida de pruebas" — la suite completa corre después, en
  el `/deploy-test` que devuelve la tarjeta a pruebas). Máximo **3 intentos** por defecto;
  si los agota, tratarlo como no corregible automáticamente.
  Si hubo corrección real, actualizar también la documentación de dominio/técnica afectada
  (regla permanente) en la misma rama, dentro del mismo commit/push. Responder en el hilo
  (mismo `parent_comment_id` que el comentario raíz del defecto):
  - Corregido y verificado → responder `Corregido`.
  - No se pudo → responder `No Corregido` + explicación (causa real, qué se intentó, qué
    se necesitaría).

**3. Cierre**: al terminar de revisar la tarjeta, si **todos** sus hilos `### ERROR-QA`
quedaron en `Corregido`: quitar el tag `release` (`tag-remove`) y mover la tarjeta Pruebas
Erróneas → **En Desarrollo** (`config.columns.en_desarrollo`). Queda igual que cualquier
tarjeta ya desarrollada esperando el ciclo manual — el desarrollador corre el despliegue a
pruebas cuando quiera, y su fase 4b la vuelve a mover sola a "Por Probar" con tag `release`.
Si queda algún hilo sin `Corregir` autorizado, o en `No Corregido`, la tarjeta se queda en
Pruebas Erróneas sin mover.

Procesamiento **secuencial** entre tarjetas (no fan-out) — a diferencia de Sprint, este
mecanismo no requiere paralelismo obligatorio por ahora.

### Liberado
Fin de flujo. En la práctica esta sección nunca se ejecuta: `kanban_api.py cards` (paso 1)
excluye por columna las tarjetas de Liberado (y de Archivado) antes de que lleguen a esta
clasificación — ver "Columnas excluidas del barrido" en `docs/flujo-entrada-y-tarjetas.md`.
