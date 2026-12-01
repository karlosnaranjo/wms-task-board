# Plantilla — Comentario de error de QA en la tarjeta

**Para qué sirve.** Cuando pruebas una tarjeta y algo sale mal, el error se reporta como
comentario en esa misma tarjeta antes de moverla a "Pruebas Erróneas". La IA lee esos
comentarios para corregir — si el comentario no dice dónde, con qué datos y qué se esperaba,
la corrección se demora o corrige otra cosa.

---

## Las 3 reglas

1. **Un error = un comentario.** Si encontraste 3 problemas, son 3 comentarios separados.
   Nunca una lista de errores en un solo comentario.
2. **Con los datos exactos que usaste.** Entorno de pruebas, fecha, entidad de negocio afectada,
   referencia, cantidades. Sin esos datos no se puede reproducir el error, y lo que no se
   reproduce no se puede corregir.
3. **Captura adjunta siempre que se pueda**, marcando con un círculo o flecha lo que está mal.

---

## La plantilla (copiar y llenar)

```
ERROR: <una línea que resuma el problema>

Dónde: <ruta del menú y pantalla, y en qué entorno de pruebas> 
Qué hice: <pasos, con los datos exactos que usaste>
Qué pasó: <lo que salió mal; si apareció un mensaje de error, copiarlo tal cual>
Qué esperaba: <lo que debía pasar según el requerimiento>
¿Pasa siempre?: <siempre / solo a veces — si es a veces, con qué datos sí y con cuáles no>
Captura: <adjunta, con lo malo marcado> 
```

---

## Ejemplo

**❌ Mal:**

> "El reporte sigue malo, revisar. También el botón de exportar a veces no funciona y los
> totales no me cuadran."

(Tres problemas mezclados, sin datos, sin pantalla, imposible saber qué probar.)

**✅ Bien:**

> **ERROR: El total del día sigue duplicado cuando hay dos turnos**
>
> **Dónde:** Reportes > Actividad diaria, en el entorno de pruebas "test3".
> **Qué hice:** Consulté el 15 de julio, sede Norte, que tuvo turno de 6am–2pm y de 2pm–10pm.
> **Qué pasó:** El registro de Juan Pérez aparece con 240 unidades.
> **Qué esperaba:** 120 unidades, que fue lo que realmente se registró (así lo pide el
> requerimiento).
> **¿Pasa siempre?:** Solo en días con dos turnos; el 16 de julio (un turno) sale bien.
> **Captura:** adjunta, con la fila de Juan Pérez marcada en rojo.

---

## Después de comentar

- Adjunta las capturas **a la tarjeta** y mueve la tarjeta a **"Pruebas Erróneas"** cuando
  termines de reportar todos los errores de tu prueba.
- La IA convertirá cada error en un hilo propio en la tarjeta. Cuando el responsable escriba
  **`Corregir`** en ese hilo, la IA lo corrige y responde ahí mismo `Corregido` o
  `No Corregido` con la explicación. Las respuestas van **dentro del hilo de cada error**,
  no como comentarios nuevos sueltos.
