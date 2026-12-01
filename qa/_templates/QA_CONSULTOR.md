# Guía de pruebas — <título en lenguaje de negocio>

<!--
Bloque de metadatos — se muestra como encabezado en las 2 hojas del Excel. Llenar
Cliente/Solicitado por SOLO si la tarjeta viene de un requerimiento (origen A): usar
`client.name`/`requested_by` de `kanban_api.py requirement <id>` (ya leídos al escribir el
plan — no hace falta volver a consultar la API para esto). Si es una tarjeta manual con tag
`IA` (origen B, sin requerimiento asociado) o esos campos vienen vacíos en el requerimiento,
dejar la línea sin valor — el Excel deja la etiqueta puesta y el valor vacío para completarlo
a mano. Entorno de pruebas y Fecha de inicio de pruebas NUNCA se llenan acá — se deciden
después (qué entorno de pruebas se usa y cuándo arranca el consultor), quedan siempre vacías.
-->
**Cliente:** <nombre del cliente si aplica (A); dejar vacío si no>
**Solicitado por:** <quien pidió el requerimiento si aplica (A); dejar vacío si no>
**Entorno de pruebas:**
**Fecha de inicio de pruebas:**

Documento para el **consultor** (no técnico). Mismo estilo que cualquier guía QA que el
proyecto mantenga en la documentación de dominio de sus repos: sin nombres de tablas,
endpoints ni comandos. Se convierte a Excel editable de 2 hojas al adjuntarse a la tarjeta
(`qa_md_to_xlsx.py`) — o a PDF si `qa_docs.flags.qa_consultor_format` está en `"pdf"`.

## Qué cambia y por qué
<explicación breve, en términos de negocio del dominio del proyecto: qué mejora o resuelve
esto para el usuario final>

## Pruebas paso a paso

<!--
Además de las pruebas del alcance declarado de la tarjeta, agregar una prueba más por cada
ítem marcado **Verificar** en `## Puntos de impacto detectados` del plan — traducido a
pantalla/proceso de negocio, nunca con nombres técnicos. El consultor no necesita saber que
viene de un análisis de impacto; para él es una prueba más, en el mismo formato.
-->

### Prueba 1 — <nombre del caso>
- **Ruta del menú:** <ej. "Reportes > Producción" o la ruta real de este proyecto>
- **Qué hacer:** <pasos en lenguaje normal>
- **Resultado esperado:** <qué debe verse o pasar, usando nombres de pantallas, columnas y
  botones tal como aparecen en el sistema>

### Prueba 2 — <nombre del caso>
- **Ruta del menú:**
- **Qué hacer:**
- **Resultado esperado:**

## Registro de resultados

| # | Prueba | Resultado (OK / Falla / N/A) | Comentarios (qué observó, datos usados, capturas) |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
