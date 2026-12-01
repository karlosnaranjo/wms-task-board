# Flujo — Por Probar, Pruebas Erróneas, despliegue a pruebas y Pruebas OK

> Columnas posteriores al desarrollo: despliegue a pruebas, corrección automática de defectos de QA y cierre en Pruebas OK.

**5. Por Probar sin tag `release` (modo de confirmación redefinido 2026-10-08):** el agente
**pregunta primero** (`AskUserQuestion`, una sola vez por el lote completo de tarjetas
elegibles del barrido, nunca tarjeta por tarjeta) si corre el skill `deploy-test` sobre
ellas. Si se confirma, publica la rama de cada tarjeta sobre la rama de integración
configurada (`develop_branch`) **y sincroniza el servidor de pruebas**
(`deploy_pruebas.server`) — mismo mecanismo que el comando manual de despliegue a pruebas
(skill `deploy-test`), reusando sus scripts, pero siempre en modo "construir sobre la rama de
integración actual" (nunca recrearla desde `main`: no hay quien conteste esa pregunta
tarjeta por tarjeta una vez confirmado el lote) y **sin** su fase de refresco de
datos de prueba (nunca reinserta datos de prueba desde aquí — eso
sigue siendo exclusivamente manual, con confirmación humana aparte). Si se
rechaza, no se toca ninguna tarjeta del lote en este barrido. Procedimiento exacto,
resolución tarjeta↔rama y manejo de fallos en la sección "Por Probar" del `SKILL.md` del
orquestador.
- Si el merge de ensayo da conflicto, o algo falla publicando/sincronizando: **nunca
  resolver a ciegas** (no hay humano para decidir lógica de negocio en conflicto durante
  el barrido) — registrar en `BLOCKED_TASKS.md`, comentar el motivo en simple y mover a
  "Pruebas Erróneas". No poner tag `release`.
- Si todo publica y sincroniza limpio: comentar el resultado (SHA de la rama de integración
  por repo), con la primera línea del comentario fija en el marcador `### DEPLOY-OK` — ancla
  que usa la corrección automática de defectos de QA en "Pruebas Erróneas" (ver más abajo)
  para saber desde dónde leer comentarios nuevos — y poner tag `release`. La tarjeta se
  queda en "Por Probar" — las pruebas del equipo deciden si pasa a "Pruebas OK" o a
  "Pruebas Erróneas".

**Límite del agente de barrido en este paso — llega hasta el servidor de pruebas
sincronizado, nunca hasta producción.** El orquestador sí publica la rama de integración
y sincroniza el servidor de pruebas sin supervisión, con las salvaguardas de arriba (nunca
conflictos a ciegas, cualquier fallo va a "Pruebas Erróneas" en vez de dejar algo a medias).
Lo que el orquestador **sigue sin tocar nunca** es un entorno real ni sus datos —
eso reinserta datos y solo puede dispararlo un humano con el comando manual equivalente.

### Pruebas Erróneas — corrección automática de defectos reportados por QA

Si existe `qa/<carpeta>/errores.md` (o la tarjeta usa el conector `files`), los errores se leen con
`kanban_api.py qa-errors list` y se marcan con `set-status ... corregido`; el archivo manda y Excel y
comentarios quedan como respaldo (ver `docs/errores-qa-archivo.md`).

Una tarjeta llega a esta columna de dos formas distintas:
- **(a)** el propio paso anterior la movió aquí por un fallo de merge/sync (conflicto o
  publicación fallida, sin tag `release`) — es corrección manual, el agente no actúa.
- **(b)** el despliegue automático SÍ tuvo éxito (tag `release` puesto, comentario
  `### DEPLOY-OK`), el equipo de QA probó ese despliegue en un entorno de pruebas y encontró
  defectos, que documentó como comentarios (y opcionalmente adjuntos de evidencia) en la
  misma tarjeta antes de moverla aquí a mano.

Este apartado cubre **(b)**, con dos fuentes de defectos que se procesan siempre las dos:

1. **Identificar defectos nuevos — origen Excel (QA Consultor, sin gate `Corregir`)**:
   localizar entre los `attachments <card>` el adjunto vigente por título (`"QA Consultor"`
   fijo, o `"QA Consultor —..."` por compatibilidad con títulos históricos — el más reciente
   por `created_at` si hay más de uno). Si no existe, o es `.pdf`, saltar este punto (sigue
   funcionando solo con el origen comentarios de abajo). Si es `.xlsx`: descargarlo
   (`kanban_api.py attach-download <id> <ruta>`) y extraer las filas Falla/Error de la Hoja
   "Pruebas" (`qa_xlsx_read_fallas.py <ruta>`). Por cada fila (identificada por su número `#`,
   estable entre versiones), buscar un hilo `### ERROR-QA #<n>` cuya segunda línea sea
   `Fuente: QA Consultor (adjunto #<id>, fila <numero>)` para ese mismo `numero`: si ya existe
   uno con el **mismo** id de adjunto, no crear otro (retomar si quedó a medias); si no existe
   ninguno, o el más reciente con id distinto quedó `Corregido` (la fila reapareció) o
   `No Corregido` (nueva versión del archivo = señal de reintentar), crear un hilo nuevo —
   **sin esperar ningún `Corregir`** — y corregir de inmediato (ver punto 4). Escape manual:
   responder `Corregir` en un hilo `No Corregido` también dispara reintento sin necesitar
   archivo nuevo.
2. **Identificar defectos nuevos — origen comentarios (legacy, con gate `Corregir` —
   compatibilidad con tarjetas previas a la convención del Excel)**: `card-comments <id>` y
   ubicar el comentario raíz `### DEPLOY-OK` más reciente como punto de corte (sin ese
   marcador — tarjeta previa a esta convención —, usar el último comentario de cierre de
   despliegue como corte equivalente). Tomar los comentarios posteriores que no sean ya un
   hilo `### ERROR-QA #<n>` de un barrido anterior, más los adjuntos nuevos (`attachments
   <card>`), descartando por título los ya conocidos del propio bot ("Plan aprobado — ...",
   `QA_TECNICO` (histórico, suspendido), `QA Consultor`/`QA_CONSULTOR` (actual e histórico)).
   Identificar los defectos DISTINTOS que describe ese material (un solo comentario de QA
   puede mezclar varios). Por cada uno, publicar un comentario raíz nuevo (`comment-card`,
   campo `message`) cuya primera línea sea `### ERROR-QA #<n>` (`<n>` contador local a la
   tarjeta, compartiendo numeración con el origen Excel), citando el comentario original de
   QA (autor, fecha, cita textual) y describiendo el defecto en términos autosuficientes.
3. **Gate de autorización — solo aplica al origen comentarios (2)**: por cada hilo
   `### ERROR-QA #<n>` de origen comentarios sin `Corregido`/`No Corregido` del agente como
   última respuesta, mirar la respuesta más reciente. Si es exactamente la palabra
   `Corregir` (case-insensitive, ignorando espacios) → proceder. Cualquier otra cosa (o
   ninguna respuesta) → no tocar ese hilo en este barrido. Los hilos de origen Excel (1) no
   pasan por este gate — se corrigen directo en el punto 4, en el mismo barrido en que se
   crean.
4. **Corregir un hilo (autorizado, o de origen Excel sin gate)**: resolver tarjeta ↔ rama
   igual que en "Por Probar" (`plan/completed/*.md`, línea `Kanban card: <id>` y su
   `Branch:`). Mismo criterio de dónde trabajar que en los hilos de `error`: checkout
   compartido si ya está en esa rama y limpio; si no, worktree temporal reabierto
   (`create_worktree.sh`, modo "reopen" — nunca `-b`). **Nunca toca el servidor ni corre
   ningún script de despliegue a pruebas** — esta corrección es exclusivamente local a la
   rama, el redeploy real sigue siendo manual (ver punto 6).
5. Verificar con la validación dirigida del repo afectado (mismo comando de "Validación
   dirigida de pruebas" — la suite completa corre después, en el `/deploy-test` que
   devuelve la tarjeta a pruebas). Máximo **3 intentos** por defecto; si los agota,
   tratarlo como no corregible automáticamente. Responder en el hilo `Corregido` (y
   verificado) o `No Corregido` + explicación. Si hubo corrección real, actualizar también
   la documentación de dominio/técnica afectada (regla permanente) en la misma rama, y
   pushear (de inmediato si fue en el checkout compartido; con `finish_worktree.sh` si fue
   en worktree reabierto).
6. **Cierre**: cuando TODOS los hilos `### ERROR-QA` de la tarjeta (cualquier origen) quedan
   en `Corregido` (rama ya pusheada): quitar el tag `release` y mover la tarjeta Pruebas
   Erróneas → **En Desarrollo**. Queda igual que cualquier tarjeta ya desarrollada esperando
   el ciclo manual — el desarrollador corre el despliegue a pruebas cuando quiera, y esa
   fase la vuelve a mover sola a "Por Probar" con tag `release`. Si queda algún hilo sin
   `Corregir` autorizado, o en `No Corregido`, la tarjeta se queda en Pruebas Erróneas sin
   mover.

Procesamiento **secuencial** entre tarjetas (no fan-out) — a diferencia de Sprint, este
mecanismo no requiere paralelismo obligatorio por ahora.

## Despliegue manual a pruebas (skill `deploy-test`)

Skill hermano `.claude/skills/deploy-test/` (fuera del alcance de este repo tal como se
arma hoy — otro proceso lo construye por separado; se referencia aquí porque el barrido de
"Por Probar" reusa sus scripts) — **invocación manual únicamente**, nunca dentro del barrido
ni de un `/loop` (el barrido tiene su propio camino automático, más limitado, para tarjetas
en "Por Probar" — ver paso 5 de la máquina de estados). Dado el nombre de una o varias
ramas:

1. Si la rama de integración (`develop_branch`) **ya existe publicada** en algún repo
   afectado, pregunta explícitamente si (a) **recrearla** desde `origin/main`
   (comportamiento histórico: rama de integración = `origin/main` + merge `--no-ff` de la(s)
   rama(s), descarta lo que tuviera de más) o (b) **construir sobre la rama de integración
   actual** sin recrearla, sin perder lo ya publicado — nunca asume una de las dos por
   defecto. Si no existe todavía en un repo, se crea desde `origin/main` sin preguntar.
   Antes de publicar, corre la **suite completa de cada repo con suite** (back/front/app)
   sobre el candidato (DEC-005, Fase 2c de `deploy-test/SKILL.md`) con `suite_runner.py
   --mode full` — es el único punto del flujo donde la suite completa corre antes de que
   QA vea el código; clasifica cada fallo (de una rama, preexistente, choque entre
   tarjetas, intermitente) y pregunta corregir ahora / publicar igual / cancelar. La rama
   de mantenimiento de pruebas (`test_suite.maintenance.branch`) entra sola a esta corrida
   cuando tiene commits nuevos. Publica con `push --force-with-lease` (backup local
   antes, si aplica).
2. Sincroniza el checkout del servidor de pruebas por SSH (`checkout -B` + `reset --hard
   origin/<develop_branch>` — nunca `pull`, si el instalador del servidor usa `--ff-only`).
3. Actualiza automáticamente, sin preguntar, la tarjeta Kanban asociada a cada rama
   desplegada (resuelta por convención `Branch:`/`Kanban card:` en `plan/*.md` o
   `plan/completed/*.md`): si estaba en "En Desarrollo" ya terminada (100% de sus
   tareas), la mueve a "Por Probar" y le pone tag `release`. Es solo un reflejo
   informativo de un despliegue ya confirmado por el usuario.
4. Deja todo listo para actualizar el entorno de pruebas (paso que sigue siendo manual).

Requiere confirmación explícita tras mostrar los commits que se descartarán. Si la rama
quedó desactualizada respecto a `main` (merge de ensayo con conflictos), el skill puede
ponerla al día y resolver los conflictos — nunca sin antes presentar un reporte simple, no
técnico, y recibir confirmación del usuario. `main` sigue siendo intocable. Parámetros
(host, clave SSH, mapeo de repos) en `config.local.json → deploy_pruebas`.

**[MANUAL — desarrollador]** tras el OK de pruebas, **liberar versión** (skill hermano
`release-version`). No lo hace el agente.

**6. Pruebas OK:** marcar tareas `DONE` (en los `.md` y en los checklist-items con
`percent:100`) y poner `Status: done` en el plan, que ya está en `plan/completed/` desde el
cierre del sprint (si un plan de flujo antiguo sigue en `plan/`, moverlo ahora). **La tarjeta
se queda en "Pruebas OK"** — el agente nunca la mueve a "Liberado" desde aquí. "Liberado" es
exclusivo de una versión realmente publicada (número + tag anotado sobre `main`); el único
camino hacia esa columna es el skill de liberación de versión, que además antepone la
versión al título con confirmación del usuario. Mover una tarjeta a "Liberado" solo porque su
plan quedó `done` sería declarar publicado algo que puede seguir únicamente en la rama de
integración/servidor de pruebas.

**[MANUAL — consultores, tras "Liberado"]** agendar con cada cliente, en el calendario
operativo del admin, la fecha y hora de actualización de versión.
