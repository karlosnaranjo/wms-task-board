---
description: Barre el Kanban admin y ejecuta la acción de cada tarjeta gestionada (skill kanban-orchestrator de task-board)
argument-hint: [--dry-run | --write] [filtros]
---

Ejecuta el skill `kanban-orchestrator` del repo de coordinación `task-board/`.

Pasos:

1. Lee completo `task-board/.claude/skills/kanban-orchestrator/SKILL.md` (es un índice corto) y sigue su procedimiento al pie de la letra.
   De sus `references/` y de `task-board/docs/` lee **solo** los archivos de las columnas que haya que procesar en este barrido, completos, justo antes de actuar.
2. Todas las rutas relativas que menciona el skill (`config.local.json`, `CLAUDE.md`, `plan/`, `tasks/`,
   `.claude/skills/kanban-orchestrator/scripts/...`, etc.) se resuelven desde `task-board/` — es la raíz de ese repo,
   no la raíz del workspace. Ejecuta sus scripts con `cd task-board && python3 .claude/skills/kanban-orchestrator/scripts/...`.
3. Los repos de producto son hermanos de `task-board/`: `back/` y `front/` (ver `CLAUDE.md` de la raíz del workspace).
4. Respeta las reglas del skill sobre confirmaciones y modo dry-run; no las omitas por venir de un comando.
5. Disciplina de lectura: nunca leas completo un archivo de más de ~20 KB; `grep -n` + `Read` con offset/limit.
6. Cierre normalizado: la ÚLTIMA línea de la salida final es exactamente `RESULTADO: OK` o `RESULTADO: BLOQUEADA — <motivo>`
   (opcionalmente una línea JSON de detalle justo antes); si te detienes a esperar una confirmación humana, NO la imprimas hasta que el proceso termine de verdad.

Argumentos del usuario: $ARGUMENTS
