---
description: Despliega rama(s) feature al entorno de pruebas QA (skill deploy-test de task-board)
argument-hint: [rama(s) a desplegar]
---

Ejecuta el skill `deploy-test` del repo de coordinación `task-board/`.

Pasos:

1. Lee completo `task-board/.claude/skills/deploy-test/SKILL.md` y sigue su procedimiento al pie de la letra.
2. Todas las rutas relativas que menciona el skill (`config.local.json`, `CLAUDE.md`, `plan/`, `tasks/`,
   `.claude/skills/deploy-test/scripts/...`, etc.) se resuelven desde `task-board/` — es la raíz de ese repo,
   no la raíz del workspace. Ejecuta sus scripts con `cd task-board && python3 .claude/skills/deploy-test/scripts/...`.
3. Los repos de producto son hermanos de `task-board/`: `back/` y `front/` (ver `CLAUDE.md` de la raíz del workspace).
4. Respeta las reglas del skill sobre confirmaciones y modo dry-run; no las omitas por venir de un comando.
5. Cierre normalizado: la ÚLTIMA línea de la salida final es exactamente `RESULTADO: OK` o `RESULTADO: BLOQUEADA — <motivo>`
   (opcionalmente una línea JSON de detalle justo antes); si te detienes a esperar una confirmación humana, NO la imprimas hasta que el proceso termine de verdad.

Argumentos del usuario: $ARGUMENTS
