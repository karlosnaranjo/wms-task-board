# Template de Requerimientos — Área de Proyectos

**Para qué sirve.** Es el formato estándar para escribir requerimientos en el módulo de
Requerimientos / tarjetas del Kanban de Desarrollo. Un requerimiento bien escrito con este
template le permite a la IA de desarrollo entenderlo a la primera y producir el plan técnico
sin devolver la tarjeta con preguntas (tag `Incompleto`), que es lo que retrasa el flujo.

Es la versión corta y de llenado directo. Si el requerimiento es grande o complejo (un módulo
nuevo, un proceso con muchas reglas), usar mejor `PROMPT-REQUERIMIENTO-USUARIO.md` (en esta
misma carpeta): una IA te entrevista y arma el documento completo.

---

## Las 5 reglas de oro (leer antes de escribir)

1. **Describe el QUÉ y el POR QUÉ, nunca el CÓMO.** Escribe "el supervisor necesita ver el
   total del día", no "agregar una columna a la tabla X" ni "crear un campo nuevo". La
   solución técnica la decide desarrollo contra el sistema real; cuando el requerimiento
   prescribe el cómo, casi siempre se descarta en análisis y solo agrega ruido.
2. **Un requerimiento = una necesidad.** Si el texto dice "y además…" con temas distintos,
   son requerimientos separados. Mezclar dos necesidades en una tarjeta hace que ninguna
   avance limpia.
3. **Un ejemplo con datos reales vale más que tres párrafos.** "El registro de Juan marca 120
   unidades en el turno de 6am–2pm; el reporte debe mostrar 120, hoy muestra 240" es
   perfecto. Los ejemplos numéricos concretos (entrada → resultado esperado) son lo que más
   ayuda a la IA y a QA.
4. **Usa los nombres tal como se ven en pantalla.** Rutas de menú ("Reportes > Actividad"),
   nombres de botones, columnas y pantallas exactamente como aparecen en el sistema. Nunca
   nombres inventados ni términos técnicos (tablas, campos, endpoints).
5. **Di qué NO incluye.** El alcance negativo evita que desarrollo asuma de más o de menos.
   "Solo aplica al reporte diario; el reporte mensual no cambia" ahorra una ronda de
   preguntas.

---

## El template (copiar y llenar)

Las secciones marcadas **(obligatoria)** deben ir siempre; si una no aplica, escribir "N/A"
en vez de borrarla. Las demás se incluyen solo cuando aportan.

```
TÍTULO (obligatoria)
Una línea: acción + módulo. Ej.: "Corregir total duplicado en reporte diario de actividad".

1. ¿QUÉ SE NECESITA Y POR QUÉ? (obligatoria)
2–4 frases: el problema o la necesidad, a quién afecta y qué se pierde hoy por no tenerlo.
Ej.: "El reporte diario duplica las cantidades cuando hay dos turnos el mismo día.
El cliente X lo usa para su cierre y hoy debe recalcular a mano."

2. ¿QUIÉN LO USA? (obligatoria)
Roles involucrados y qué hace cada uno. Ej.: "El supervisor lo consulta;
el usuario final solo registra desde la app."

3. ¿DÓNDE EN EL SISTEMA? (obligatoria)
Ruta exacta del menú y pantalla, o "pantalla nueva" si no existe.
Ej.: "Reportes > Actividad > pestaña Día" / "app > pantalla de registro".

4. ¿CÓMO DEBE COMPORTARSE? (obligatoria)
Paso a paso en lenguaje normal, desde la acción del usuario hasta el resultado.
Si es un cambio: cómo funciona HOY y cómo debe funcionar DESPUÉS.

5. EJEMPLO CON DATOS REALES (obligatoria)
Al menos uno: datos de entrada → resultado esperado. Con números y nombres reales
(cliente, referencia, cantidades, fechas). Si es un error, incluir un caso real donde
ocurre.

6. CASOS ESPECIALES
Situaciones raras y qué debe pasar en cada una: "¿qué pasa si no hay datos ese día?",
"¿y si cambió a mitad de proceso?", "¿y con dos sedes?".
Formato: <situación> → <comportamiento esperado>.

7. QUÉ NO INCLUYE (obligatoria)
Lo que queda explícitamente fuera de esta entrega, aunque parezca relacionado.

8. ¿CÓMO SABREMOS QUE QUEDÓ BIEN? (obligatoria)
Lista verificable, en lenguaje de usuario. Cada punto debe poder probarse:
- "Al abrir el reporte del 15 de julio con dos turnos, el total muestra 120 y no 240."
- "El botón Exportar sigue funcionando igual."

9. EVIDENCIA ADJUNTA
Qué archivos van adjuntos y qué muestra cada uno. Capturas del problema (con lo
relevante marcado), ejemplos en Excel, videos. Si el requerimiento nace de un caso
real, la captura de ese caso es casi obligatoria.

10. PRIORIDAD Y FECHA (obligatoria)
Urgencia, por qué, y fecha objetivo si existe compromiso con el cliente.
```

---

## Ejemplo completo (bueno vs. malo)

**❌ Como NO escribirlo:**

> "Los clientes se quejan del reporte, sale malo cuando hay varios turnos.
> Agregar un filtro de turno a la tabla y corregir la consulta para que no sume doble.
> Urgente."

Problemas: no dice qué reporte ni dónde, no hay ejemplo, prescribe la solución ("agregar un
filtro", "corregir la consulta"), no dice cómo verificar que quedó bien. La IA devolverá la
tarjeta con 4–5 preguntas antes de poder planear.

**✅ Como SÍ escribirlo:**

> **TÍTULO:** Corregir cantidades duplicadas en el reporte diario cuando hay dos turnos
>
> **1. Qué y por qué:** Cuando hay dos turnos el mismo día, el reporte diario muestra las
> cantidades duplicadas. El cliente Acme lo usa para su cierre y hoy recalcula a mano cada día.
>
> **2. Quién lo usa:** El supervisor lo consulta cada mañana; administración lo exporta
> los viernes.
>
> **3. Dónde:** Reportes > Actividad > pestaña "Día".
>
> **4. Comportamiento:** Hoy: al consultar un día con dos turnos, cada registro aparece con
> el doble de lo real. Después: cada registro debe aparecer con lo que realmente ocurrió,
> sin importar cuántos turnos hubo, y si sirve verlo por turno, poder distinguirlos.
>
> **5. Ejemplo real:** El 15 de julio, el registro de Juan Pérez sumó 120 unidades de la
> referencia REF-4501 (turno 6am–2pm). El reporte muestra 240. Debe mostrar 120.
>
> **6. Casos especiales:** Día con un solo turno → sigue igual que hoy. Registro que abarcó
> los dos turnos → debe verse la suma real de ambos, no duplicada.
>
> **7. No incluye:** El reporte mensual y los tableros en pantalla no cambian en esta entrega.
>
> **8. Cómo sabremos que quedó bien:** Al abrir el reporte del 15 de julio, Juan Pérez
> muestra 120 y no 240. Un día de un solo turno muestra lo mismo que antes del cambio.
> El total general del día coincide con la suma de los registros.
>
> **9. Evidencia:** Captura del reporte del 15 de julio con el valor duplicado marcado en rojo
> (adjunta).
>
> **10. Prioridad:** Alta — el cliente cierra su semana con este reporte cada viernes.

---

## Después de crear el requerimiento

- **La IA puede hacer preguntas.** Si algo falta, la tarjeta recibe el tag `Incompleto` y
  cada duda llega como un comentario separado, asignada a quien creó el requerimiento.
  **Responder cada pregunta en su propio hilo**, no todas en un comentario nuevo. La tarjeta
  no avanza hasta que todas las preguntas tengan respuesta.
- **Cuanto mejor el requerimiento, menos rondas de preguntas** — un requerimiento que sigue
  este template completo normalmente pasa directo a plan técnico en el primer barrido.
- Si tienes una idea técnica de cómo resolverlo, escríbela al final como sugerencia abierta
  ("quizás se podría…"), nunca como instrucción — desarrollo la evaluará contra el sistema
  real.

---

## Checklist rápido antes de guardar

- [ ] El título dice acción + módulo en una línea.
- [ ] Todas las secciones obligatorias están llenas (o marcadas N/A).
- [ ] Hay al menos un ejemplo con datos reales (entrada → resultado esperado).
- [ ] No hay nombres técnicos (tablas, campos, consultas) ni solución impuesta.
- [ ] Dice explícitamente qué NO incluye.
- [ ] Los criterios de "quedó bien" se pueden probar uno a uno.
- [ ] Las capturas/archivos mencionados quedaron realmente adjuntos.
- [ ] Es UNA sola necesidad (si hay "y además…", partir en otro requerimiento).
