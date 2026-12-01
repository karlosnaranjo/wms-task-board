# Backlog: análisis y redacción del plan

> Procedimiento del barrido para tarjetas en Backlog: análisis, preguntas y redacción del plan. Parte del skill `kanban-orchestrator` (índice y preparación en `../SKILL.md`). Para esta columna se lee SOLO este archivo. Lo de uso poco frecuente está aparte: `backlog-preguntas-y-gates.md` (hilos de pregunta `incompleto`, Gate 1, PDF del plan y estimación de tiempos: los dos últimos y el Gate 1 están apagados) y `aprobacion-plan.md` (cuando el plan ya tiene `Status: approved`: crear tareas y mover a Sprint, gate de tamaño).

### Backlog (config.columns.backlog)
- Con tag `analisis` → **NO actuar** (plan espera aprobación manual).
- Con tag `incompleto` → releer comentarios agrupando por hilo de pregunta (ver "Hilos de
  pregunta" abajo); si **todos** los hilos quedaron respondidos, quitar `incompleto` y
  continuar al análisis; si falta alguno, dejar nuevas preguntas solo para lo pendiente (no
  repetir lo ya respondido).
- Sin `analisis` ni `incompleto` → **primero, reanudación**: buscar en `plan/` y
  `plan/completed/` un `.md` cuyo encabezado tenga `Kanban card: <id-de-esta-tarjeta>` (o con
  prefijo `<number>-<id>-` en el nombre). Si existe y está completo (llega hasta
  `## Historial`) → **NO reescribirlo**: poner tag `analisis` directamente y pasar a la
  siguiente tarjeta. Si existe a medias (ej. termina en un marcador `<!-- CONTINUA: ... -->`)
  → completarlo desde donde quedó, nunca redactarlo de cero. Solo si no existe ningún plan,
  leer la necesidad (requerimiento o tarjeta, + adjuntos — ver "Lectura de adjuntos" abajo):
  - **Falta info** → escribir las preguntas (ver "Hilos de pregunta" en `backlog-preguntas-y-gates.md`), poner
    `incompleto`, asignar.
  - **Completa** → escribir el plan con `_template_plan.md`. El plan debe cumplir **cuatro
    reglas obligatorias**:
    1. **Corto y sin repetir (DEC-007)**: el plan NO lleva las secciones "Contexto embebido" ni
       "Análisis técnico". Cada dato se escribe UNA sola vez, en el lugar donde se usa: lo que una
       tarea necesita (rutas, nombres, reglas, contratos, entidades y campos) va en el bloque
       `#### Contexto` de ESA tarea; lo que ve el desarrollador va en el Resumen. Nunca referenciar
       un adjunto ("ver PDF sección X"): lo que haga falta de él se resume dentro de la tarea que
       lo usa. Tope orientativo del plan completo: ~25 KB (unas 6 tareas con ~2 KB de contexto
       cada una). Un agente que solo lee su tarea debe poder ejecutarla sin abrir el plan.
    2. **Resumen para el desarrollador sin tecnicismos**: inmediatamente después de "Objetivo" y
       antes de "Alcance", la sección `## Resumen para el desarrollador (sin
       tecnicismos)` — español llano, sin nombres de tablas/columnas/modelos/controladores/
       endpoints ni jerga técnica, usando pantallas/menús/botones tal como aparecen en el front
       (mismo criterio de audiencia que cualquier guía QA que el proyecto mantenga). Existe
       porque el resto del plan está lleno de detalle técnico que termina confundiendo al
       desarrollador que aprueba — hoy eso lleva a que apruebe sin leer; esta sección debe
       bastar por sí sola para que decida con confianza, **sin tener que bajar a leer el resto
       del plan para confirmar si algo puntual quedó cubierto**. "Sin tecnicismos" es sobre el
       VOCABULARIO (nada de nombres de archivo/clase/tabla/columna/query), nunca sobre el
       CONTENIDO — no es una licencia para resumir de más y perder síntomas, casos borde o
       decisiones de alcance reales. No tiene un largo fijo (ni "3-6 líneas"): tan larga como
       haga falta para que nada quede afuera. Reglas obligatorias:
       - Un síntoma/pantalla/columna distinto por viñeta — nunca fusionar varios en una frase
         genérica que pierda alguno (ej. si el reporte tiene 3 problemas distintos en 3 columnas
         distintas, son 3 viñetas, no una).
       - Toda decisión de alcance real (cada `SÍ`/`NO` de la sección técnica "Alcance / Fuera de
         alcance") tiene aquí su espejo en lenguaje llano: qué se corrige en esta tarjeta, y qué
         se detectó pero se deja pendiente/fuera de alcance (con una frase de por qué, y si hay
         un paso de verificación en el QA Consultor sobre ese punto, decirlo). Nunca dejar un
         hallazgo "en el aire" — o se dice que se corrige, o se dice explícitamente que no y por
         qué.
       - Si un hallazgo nuevo aparece después de escrito el plan (ej. el desarrollador o el
         usuario lo señala al revisar el borrador), esta sección se actualiza en el mismo cambio
         que el resto del plan — nunca queda un hallazgo reflejado solo en las tareas/
         Alcance sin su reflejo aquí.
       Ver la plantilla en `_template_plan.md` para el detalle exacto de qué cubrir.
    3. **Detalle de tareas**: al final, una entrada completa por cada TASK con la estructura de
       `tasks/_template.md`, para que un agente cree todas las tareas en el task planner leyendo
       solo el plan.
    4. **Nombre del archivo**: `<requirement_number>-<slug>.md` si hay requerimiento; si no,
       `<card.number>-<card.id>-<slug>.md` (card.number se repite entre tarjetas, card.id lo
       hace único — por eso ambos).

    Cuando el plan ya tenga `Status: approved`, el procedimiento sigue en `aprobacion-plan.md`.

    Con el plan escrito en disco, **poner tag `analisis` de inmediato** (el tag es el
    checkpoint: el board refleja el avance aunque el barrido se corte a mitad). Después, y
    solo si `plan_review.flags.enabled` es `true` (apagado por defecto en este proyecto),
    correr la auditoría automática de plan (Gate 1 — ver `backlog-preguntas-y-gates.md`; apagado por defecto); sus hallazgos, si los
    hay, quedan en el plan y en un comentario de la tarjeta. No generar tareas en el Kanban
    todavía.

    **Puntos de impacto detectados (graphify)**: antes de diseñar las tareas y los
    Sprints/tareas, por cada archivo/pieza existente que el requerimiento va a modificar,
    consultar el grafo (`mcp__graphify__get_neighbors`/`shortest_path`, o el CLI `affected` si
    hace falta más profundidad — ver "Contexto de relaciones entre código" arriba) para saber
    quién depende hoy de esa pieza. Volcar el resultado en la nueva sección del plan
    `## Puntos de impacto detectados` (ver `plan/_template_plan.md`): un ítem por dependiente
    real, marcado **Modificar** (se vuelve tarea en Sprints) o **Verificar** (no cambia código,
    pero sí debe probarse que sigue funcionando — entra al QA Consultor y a "Validaciones
    requeridas"). Esto es lo que evita que el desarrollo deje cabos sueltos: el plan ya declara
    de entrada todo lo que el cambio alcanza, no se descubre recién al cerrar el sprint (el
    `diff_impact` del cierre, ver "Sprint" más abajo, pasa a ser el **verificador** de que el
    desarrollo cubrió esta lista, no el descubridor). Si el requerimiento es una funcionalidad
    nueva sin pieza existente que modificar, esta sección queda vacía con una nota explícita
    ("funcionalidad nueva, sin punto de anclaje en el grafo") — no es un hueco, es el caso
    esperado. También evita que `max_repos_touched` quede subestimado por una dependencia real
    que el requerimiento no menciona.

  **Sugerencia de división**: si el plan recién escrito supera `sprint_budget.size_gate`
    (hoy más de `max_claude_tasks` tareas `claude` o más de `max_repos_touched` repos),
    anotar en su sección `## Estimación de tiempos` una recomendación explícita de dividirlo
    en sub-tarjetas más chicas por dominio/pantalla — nota para el humano al aprobar, no
    bloquea la redacción ni dispara un subagente.

  **Tamaño de cada tarea (DEC-006/007)**: cada TASK cabe en una sola pasada de un agente
    (~25 llamadas). Límites que `tasks/_scripts/gen_tasks.py` **verifica y hace cumplir** (aborta
    al crear las tareas si se incumplen, salvo `--force`): como máximo **8 entradas en "Archivos
    permitidos"** (~6 archivos de código + su spec), **Contexto de hasta 4.500 caracteres** y
    **8 tareas `claude` por tarjeta**. Además: un solo asunto por tarea y nunca una migración
    mezclada con endpoints o pantallas. Si no cabe, se parte al redactar el plan (p. ej. "entidades
    + migración" / "servicios + endpoints" / "textos + docs"), cada parte con su dependencia. Si lo
    que sobra es el número de tareas (más de 8, o más de 2 repos), se propone partir la **tarjeta**
    en hijas (p. ej. MED-03A/MED-03B) y se redacta el plan solo de la primera; las demás se
    planifican cuando la anterior esté en `main`. Cada TASK lleva su bloque `#### Contexto` con lo
    que el agente necesita (rutas, nombres, contratos, reglas): el agente no lee el plan.

  **Tope de lote**: máximo `backlog_analysis.max_cards_per_sweep` (config) redacciones de
  plan nuevas por barrido — las tarjetas más antiguas en la columna primero; las que sobren
  quedan anotadas en el reporte final para el siguiente barrido. Reanudar, completar o
  tagear planes ya escritos NO cuenta contra el tope (es barato); solo cuentan los planes que
  hay que redactar desde cero.

  **Sin sub-subagentes**: si el análisis se delega en subagentes (uno por tarjeta), cada
  redactor investiga con sus propias herramientas (Read/Grep/Bash) — tiene **prohibido
  lanzar agentes hijos**; una sola investigación descontrolada delegada a un agente hijo
  puede consumir una cantidad desproporcionada de tokens de caché en un solo barrido.

#### Lectura de adjuntos (control de costo, aplica a todo el barrido)

- **Preferir `.md` sobre PDF**: si la tarjeta tiene un adjunto markdown (o el mismo
  documento en `.md` y PDF), leer SOLO el `.md`. El usuario adjunta los documentos de
  especificación grandes en markdown precisamente para esto.
- **PDF largo (más de ~10 páginas) sin `.md` equivalente**: extraer su texto UNA sola vez a
  `context/<ID-o-lote>/<doc>.md` (con `pdftotext` o `pypdf`) y todos los agentes del barrido
  leen esa copia. **Deduplicar por contenido**: el mismo documento adjunto a varias tarjetas
  tiene attachment IDs distintos pero bytes iguales — extraer una vez y compartir. **Nunca**
  renderizar un PDF largo con la herramienta Read (cada página se procesa como imagen: un
  orden de magnitud más caro que texto).
- Imágenes (capturas de evidencia) y PDFs cortos (≤10 páginas) se leen normal.
