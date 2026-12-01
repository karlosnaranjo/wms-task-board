# Flujo — qué tarjetas toma el agente y cómo se crean

> Detalle de la regla de entrada del barrido, las columnas excluidas, los dos orígenes (requerimiento / manual con tag `ia`) y la creación de tarjetas desde sesiones de IA. Índice y reglas permanentes: `../CLAUDE.md`.

## Regla de entrada — qué tarjetas toma el agente

En cada barrido, solo tarjetas **no archivadas/eliminadas** que cumplan UNA:
- **(A)** tienen un `Requirement` asociado (`requirement.kanban_card_id` = id de la tarjeta), o
- **(B)** tienen el tag **`ia`** (`config.tags.ia`).

Todo lo demás se **ignora**. Para incorporar una tarjeta manual al flujo: ponerle el tag `ia`.

### Columnas excluidas del barrido (Liberado, Archivado)

`kanban_api.py cards` (el único punto de entrada del barrido a la lista de tarjetas) excluye
además, sin excepción, cualquier tarjeta cuya columna sea **Liberado** (`config.columns.liberado`)
o **Archivado** (`config.columns.archivado`) — sin importar tags o si tiene requerimiento. No es
solo un filtro de "no actuar": esas tarjetas **ni siquiera se traen** en la lista que recorre el
barrido, así que no consumen contexto ni cuentan para ningún tope (`max_cards_per_sweep`, etc.).
Nada en el flujo del orquestador ni en el comando de liberación de versión necesita leer el
contenido de una tarjeta ya en Liberado: ese comando solo **escribe** hacia esa columna (mueve
tarjetas puntuales que él mismo identifica por id, nunca escanea lo que ya hay), y el manual de
novedades sale del changelog versionado, no del board. Si en el futuro algo necesitara consultar
una tarjeta específica ya archivada/liberada por id, `kanban_api.py card <id>` sigue funcionando
sin este filtro — la exclusión es solo del listado masivo (`cards`) que usa el barrido.

Tarjetas de Liberado se archivan (`kanban_api.py archive <id>`, endpoint
`POST kanban/cards/{id}/archive`) para que dejen de aparecer también en el board por defecto;
`unarchive <id>` revierte.

**Filtro adicional por desarrollador (varias máquinas corriendo el orquestador en
paralelo)**: si `config.developer.filter_by_assignee` es `true` (por defecto `false` —
opt-in, no rompe el caso de una sola máquina), la tarjeta además debe tener
`config.developer.user_id` en sus `assignees` para que ESTA máquina la gestione. Una tarjeta
sin ningún assignee **se ignora** (no la toma la primera máquina que pase — espera a que un
humano la asigne en el admin). Cada máquina configura su propio `developer.user_id`/`name`
en su `config.local.json` (fuera de git); esto es lo que evita que dos orquestadores en
máquinas distintas choquen escribiendo sobre la misma tarjeta.

### Dos orígenes, mismo flujo

| | (A) Con requerimiento | (B) Manual con tag `ia` |
|---|---|---|
| Leer necesidad | `GET requirements/{id}`: `description`, `field_values`, `comments` (campo `body`) + adjuntos | La tarjeta: `description`, `comments` (campo `message`) + adjuntos |
| Preguntar | `POST requirements/{id}/comments` (campo **`body`**) | `POST kanban/cards/{card}/comments` (campo **`message`**) |
| Leer respuestas | hilo `comments` del requerimiento | `GET kanban/cards/{card}/comments` |
| Asignar `incompleto` a | `created_by` del requerimiento (respaldo `assigned_to`) | quien esté en `assignees`; si no hay, sin asignar + aviso en comentario |

En ambos orígenes el agente **lee los adjuntos** (vía `GET kanban/card-attachments/{id}/open`)
para el análisis técnico — con una regla de control de costo: preferir siempre el adjunto `.md`
sobre el PDF del mismo documento; un PDF largo sin `.md` se extrae a texto UNA sola vez en
`context/` (deduplicando por contenido) y todos los agentes leen esa copia, nunca renderizando
el PDF por páginas. Detalle en "Lectura de adjuntos" del `SKILL.md` del orquestador.

**Preguntar con dudas — nunca todas juntas en un comentario**: si hay más de una pregunta,
cada una va en su **propio comentario**, nunca todas listadas dentro de un solo comentario del
bot (así el usuario responde cada una por separado, sin tener que reescribir pregunta+respuesta
en el mismo hilo). El formato del cuerpo depende del origen, porque no ambos se renderizan
igual en el admin (a verificar contra el admin real de este proyecto — el comportamiento de
abajo es el heredado del mecanismo original y debe confirmarse la primera vez que se use):
- **(B) `message`** (tarjeta): si el admin lo renderiza como HTML sanitizado (mismo sanitizador
  que la descripción de tarjeta) → cada pregunta es HTML.
- **(A) `body`** (requerimiento): si el admin lo muestra como texto plano, sin sanitizador → las
  preguntas van en texto plano, nunca con etiquetas HTML crudas.

Detalle completo del mecanismo de hilos (marcador, `parent_comment_id`, cómo se relee) en el
`SKILL.md` del orquestador, sección "Hilos de pregunta".

### Creación de tarjetas manuales desde sesiones de IA (origen B)

El barrido del orquestador nunca crea tarjetas, pero una **sesión interactiva** de Claude sí
puede crearlas cuando el usuario lo pide (`POST kanban/cards`, columna Backlog). Reglas de
formato al crearlas (confirmar contra el sanitizador real del admin de este proyecto la primera
vez que se use — lo de abajo es el comportamiento heredado del mecanismo original):

- La `description` (el requerimiento) va en **formato HTML**, nunca en Markdown crudo, si el
  admin la renderiza así. Verificar qué etiquetas permite el sanitizador del front admin de
  este proyecto antes de asumir el mismo set que otro admin (`p`, `div`, `br`, `b`/`strong`,
  `i`/`em`, `u`, `s`/`del`, `ul`, `ol`, `li`, `span` con `style`, `a`, `img` es un punto de
  partida razonable, pero no asumir que es idéntico sin confirmarlo).
- Si el usuario tiene el modal de la tarjeta abierto mientras se actualiza por API, un guardado
  posterior desde ese modal puede pisar la descripción con lo que el formulario tenía cargado —
  verificar el contenido tras el guardado del usuario y reaplicar si hace falta.
- Las **imágenes que el usuario adjuntó como prompt en la conversación** (capturas, evidencia)
  deben quedar **adjuntas a la tarjeta** (`POST kanban/cards/{card}/attachments`) con nombre de
  archivo y título descriptivos, y la descripción debe mencionar que la evidencia está adjunta.
- **Cualquier archivo de `context/` que la descripción cite como fuente — el prototipo `.jsx`
  de `context/modules/`, `PLAN_DESARROLLO.md`, cualquier `ARQUITECTURA_*.md`, o cualquier otro
  artefacto de referencia necesario para entender lo que la tarjeta pide — va adjunto
  físicamente a la tarjeta (`POST kanban/cards/{card}/attachments`), nunca solo referenciado
  por ruta en la descripción.** Esto incluye `PLAN_DESARROLLO.md` explícitamente: si la
  descripción cita sus secciones/principios (como hacen por convención todas las tarjetas de
  módulo), el archivo completo se adjunta también, con un título como
  `"Contexto — PLAN_DESARROLLO.md"`. La descripción sigue resumiendo qué especifica cada fuente
  (para que se lea sin abrir el adjunto), pero el archivo real queda cargado en la tarjeta — el
  analista de Backlog no debe depender de que el checkout local del workspace siga teniendo esa
  ruta, ni de que `context/` (no versionado) siga existiendo igual más adelante. Si la misma
  fuente aplica a varias tarjetas distintas (`PLAN_DESARROLLO.md` es el caso típico — o un
  patrón de integración embebido en el prototipo de otro módulo, como el componente de planilla
  en vivo dentro de `CalendarioDeportivo.jsx`), se adjunta una copia en cada tarjeta que la
  necesite, con un título que aclare para qué sirve ahí. Título de adjunto sugerido para
  prototipos: `"Prototipo funcional — <archivo>"`. Confirmar (o el usuario ya la usó, ver
  historial de tarjetas Fase 0/1) contra el sanitizador real del admin, igual que con la
  descripción.
- **Si la tarjeta trae un prototipo `.jsx` adjunto, la descripción debe incluir siempre el
  aviso de alcance** (ver "Prototipo funcional = contrato mínimo de comportamiento" arriba):
  que el adjunto especifica funcionalidad/UX (pantallas, flujos, campos, reglas de negocio,
  estados) pero no estilo visual, y que el desarrollo sigue el design system real del proyecto
  y las "Reglas de diseño del sistema" del `CLAUDE.md` raíz, no la apariencia del prototipo.
  Nunca crear una tarjeta con prototipo adjunto sin este aviso — ver plantilla de descripción
  en las tarjetas F1-01/F1-02/F1-03 (Fase 1) para el texto exacto ya usado.
- **Tags de toda tarjeta nueva (regla del dueño, permanente).** Siempre `Feature` (o `Fix` si es una
  corrección), por nombre (los ids salen de `kanban_api.py tags`; no se asumen). Este tablero no tiene
  tags de producto: el repo que toca la tarjeta (`back`, `front` o ambos) se declara en el plan.
- El tag `ia` (para que el orquestador tome la tarjeta como gestionada) va solo si el dueño no pide
  crearla sin él; si pide "sin tag IA", se crea sin `ia` y el dueño lo agrega cuando quiera que
  entre al flujo.
