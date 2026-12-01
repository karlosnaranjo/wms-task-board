---
name: armar-cola
description: Arma, conversando, la cola de tarjetas que ejecutará `tasks/_scripts/run_queue.py` (una sesión limpia por tarjeta, varias a la vez, fusión a `main`) y deja el JSON listo con el comando para correrlo desde la terminal. Lista SOLO las tarjetas con tag `Version` y sin tag `Stand By`, ordenadas por columna del Kanban; el usuario elige por número; infiere repos, orden y prerrequisitos y pregunta solo lo que decide el usuario. NO ejecuta la cola. Úsalo cuando el usuario pida "armar una cola", "preparar la corrida de tarjetas" o "/armar-cola".
---

# armar-cola — preparar una cola para `run_queue.py` (FACTORY)

Entrevista corta que termina en `tasks/_queues/<NOMBRE>.json`. **Nunca ejecuta la cola**: dura horas y debe correr desde
la terminal, fuera de una sesión de Claude. Cómo funciona el runner: `docs/ejecucion-por-cola.md`.

Helper (todo lo determinista): `python3 .claude/skills/armar-cola/scripts/build_queue.py` (`list`, `evidence`, `write`;
correr desde `task-board/`). Si un comando falla por "no se pudo conectar", reintentar.

## Reglas

- Hablar en español y nombrar **siempre las tarjetas por título** (el número de serie, ej. `SOP-07`, y el id solo entre paréntesis).
- Preguntar solo lo que decide el usuario. **El orden, los repos y los prerrequisitos NO se piden**: se infieren (paso 3).
- Cantidades que no entran en un `AskUserQuestion` (4 opciones máx.) se piden como texto libre en el chat.
- Reglas fijas (solo se mencionan en el resumen): cada sesión desarrolla una tarjeta completa y la fusiona a `main`; dos sesiones nunca
  comparten repo; la cola nunca toca datos de clientes.

## Pasos

1. **Listar.** `build_queue.py list` → solo tarjetas con tag `Version` y **sin** `Stand By` (las que están en pausa a propósito no se
   muestran). Presentarlas en una tabla numerada (1, 2, 3…) **ordenada por columna del Kanban** — Backlog → Sprint → En Desarrollo →
   Por Probar → Pruebas Erróneas → Pruebas OK — con la columna como encabezado o primera columna: título, número de serie, columna,
   tags y una marca si `merged_to_main` (ya está fusionada: no conviene meterla). Si la lista viene vacía, decir que ninguna tarjeta
   tiene el tag `Version` todavía (lo pone el humano) y terminar. Pedir en texto libre: *los números separados por coma* y un
   *nombre* para la cola (letras, números, `-`, `_`).
2. **Condiciones** (`AskUserQuestion`): *cuántas tarjetas a la vez*: 2 (Recomendada) / 1 / 3 (más riesgo de memoria en WSL; las
   pruebas pesadas se coordinan con los otros proyectos mediante 2 cupos de máquina).
3. **Inferir repos, orden y prerrequisitos.** `build_queue.py evidence <números elegidos>` → leer los fragmentos de dependencia, el
   plan si existe y `repos_hint` (lo que dice el título entre paréntesis). Decidir los `repos` de cada tarjeta (de `back`, `front`,
   `app`, `web`; máximo los que permita el `size_gate`) y qué tarjeta necesita a cuál (`depends`): solo dependencias reales (usa algo que
   la otra introduce, rama que nace de otra); compartir pantalla o archivos no basta. Una dependencia que NO está en la selección pero
   sí en el tablero va en `--external` con su id (se da por hecha cuando su rama ya está fusionada a `main`); si no está fusionada,
   avisar que esa tarjeta debería entrar en la cola. Mostrar el resultado en simple ("X va después de Y porque…", repos por tarjeta) y
   pedir confirmación (`AskUserQuestion`: "Así está bien" / "Ajustar").
   **Choques con ramas aún sin fusionar**: `evidence` trae también `compatibilidad` por tarjeta — `solapes` (archivos que el plan nombra, o que su
   rama ya cambió, y que también cambió otra rama abierta sin fusionar a `main`) y `simbolos_retirados_usados` (una función que otra rama eliminó y
   esta usa). Contárselo al usuario en simple, por título, y preguntar (`AskUserQuestion`): *Que va después de esa otra tarjeta
   (Recomendada: agregarla como `depends`/`external`)* / *Dejarla así y asumir el choque* (la sesión que fusiona a `main` lo resolverá). Sin avisos,
   decirlo en una línea.
4. **Escribir.** `build_queue.py write --name <N> --cards <números en orden de prioridad> --repos '<json>' --depends '<json>'
   [--external '<json>'] --max-parallel <n>`. Si el nombre ya existe, ofrecer otro (o `--force` solo si el usuario lo pide). Si
   devuelve errores, corregirlos con el usuario y repetir. El comando valida con la misma validación del runner y corre `--dry-run`.
5. **Entregar.** Mostrar la ruta completa del JSON, las oleadas del `dry_run` y los dos comandos tal como los devuelve el helper (el
   normal y el de segundo plano con `nohup`). Recordar en una línea: se puede detener con Ctrl-C y relanzar para retomar; el reporte
   queda en `TRASPASO_<NOMBRE>.md`; tarda horas y no se lanza desde dentro de una sesión de Claude. No ejecutarlo.
