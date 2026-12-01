/kanban Procesa SOLO la tarjeta {number} — {title} (id {card_id}) y deja de procesar ahí; ignora todas las demás tarjetas del tablero.

Autorización del dueño del producto, vigente en esta sesión y sin preguntar nada: aprobar tú mismo el plan, crear tareas, pasar a Sprint, desarrollar completa, fusionar a `main` y correr migraciones/seed en local. No uses AskUserQuestion; si algo es ambiguo, elige la opción recomendada y anótala en el plan.

Sigue al pie de la letra la sección "Flujo de cada tarjeta" de `task-board/docs/ejecucion-por-cola.md` (léela completa antes de empezar) y las reglas de consumo de `task-board/CLAUDE.md` (DEC-006: un agente por tarea, máx. 2 en paralelo en repos distintos, pruebas solo dirigidas). Todo `Agent` lleva `model: "{agent_model}"` (un hook rechaza otro valor o su omisión; DEC-008: nunca Opus). Lectura: nunca leas completo un archivo de más de ~20 KB (planes, `CLAUDE.md` de repos, `DECISIONS.md`, repositorios/servicios grandes): usa `grep -n` y `Read` con `offset`/`limit`, y no releas lo ya leído.

Esta sesión es sin pantalla (`claude -p`): nadie te reactiva después de terminar un turno. Lanza cada agente y espera su resultado en la misma llamada (nada de segundo plano), y NUNCA termines tu turno mientras quede trabajo pendiente: solo termina cuando la tarjeta esté fusionada a `main` o BLOQUEADA.

Pruebas (regla del runner; medido en los logs de las colas: ~40 corridas por tarjeta y ~6 cortadas por el tope del comando): los agentes de tarea corren como máximo 2 veces los archivos de test de SU tarea (`PLAN_WT=<plan> tasks/_scripts/<repo>-test.sh "<patrón>"`, que ya no incluye `tsc` ni lint) y nunca repiten un comando idéntico sin cambios de código. El typecheck y la validación de la tarjeta los corres TÚ, el hilo principal, UNA sola vez por repo cuando terminen todas las tareas `claude` (las manuales o humanas no cuentan): `<repo>-test.sh --check` y luego los archivos de prueba de la tarjeta, lanzados con `--detach` y esperados con `--wait <id>` (repite la llamada mientras diga STILL_RUNNING). Es la única excepción a «nada de segundo plano»: el comando de Bash muere a los 600 s. Un comando cortado por tiempo (exit 124/143, TIMEOUT o BUSY) nunca se relanza igual.

Datos de esta tarjeta:
- Repos previstos: {repos}. Id del plan / rama: `{number}-{card_id}-<slug>` → `feature/{number}-{card_id}-<slug>`.
- Dependencias ya fusionadas a `main`: {depends}. Léelas de `main`, no las reconstruyas.
- {context_note}
- Si ya hay plan, tareas, worktree o commits de esta tarjeta, REANUDA: no rehagas lo ya hecho (el intento anterior pudo cortarse).

Termina siempre con un resumen de máximo 10 líneas (qué se hizo, pendientes manuales) y, como ÚLTIMA línea exacta, una de estas dos:
RESULTADO: OK
RESULTADO: BLOQUEADA — <motivo corto>
