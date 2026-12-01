---
description: Arma conversando una cola de tarjetas del Kanban (solo tag Version, sin Stand By, ordenadas por columna) para run_queue.py y deja el comando listo para correr en la terminal
---

Invoca el skill `armar-cola` (`task-board/.claude/skills/armar-cola/SKILL.md`) y sigue sus pasos: lista las tarjetas con tag
`Version` y sin tag `Stand By`, ordenadas por columna del Kanban; el usuario elige por número; los repos, el orden y los
prerrequisitos se infieren; se pregunta cuántas a la vez y se escribe `task-board/tasks/_queues/<NOMBRE>.json`. Termina dando en el
chat la ruta y el comando para ejecutarlo desde la terminal. **No ejecuta la cola.**

Argumentos opcionales (nombre de la cola o números de tarjeta ya elegidos): $ARGUMENTS
