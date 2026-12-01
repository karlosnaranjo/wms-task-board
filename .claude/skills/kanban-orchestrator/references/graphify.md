# Contexto de relaciones entre código (graphify)

> Cuándo y cómo usar las tools de graphify desde el barrido. Parte del skill `kanban-orchestrator`: índice y preparación en `../SKILL.md`. Las menciones a otras secciones "más abajo/arriba" están en el archivo hermano de `references/` que corresponda a esa columna.

## Contexto de relaciones entre código (graphify)

Además del `CLAUDE.md`/docs de cada servicio, puede existir un grafo real de dependencias de
los repos (imports, llamadas, herencia) disponible como tools MCP — para no depender solo de
la memoria del agente sobre qué archivo toca a cuál otro. **Factory no usa graphify** (decisión del dueño): no hay grafo ni se refresca. Si las tools no responden, tratarlo como
no disponible, no como un error:

- `mcp__graphify__get_neighbors` / `query_graph` / `shortest_path` / `god_nodes`: explorar
  el grafo (qué importa o es importado por qué, comunidades/hubs). Es la herramienta de
  **descubrimiento**, y se usa **al redactar el plan** (paso 2 de la máquina de estados):
  por cada pieza existente que el requerimiento va a modificar, consultar quién depende de
  ella hoy y volcarlo en `## Puntos de impacto detectados` del plan (ver
  `plan/_template_plan.md`) — así el plan ya declara de entrada todo lo que el cambio
  alcanza, en vez de descubrirlo recién al cerrar el sprint. También evita subestimar
  `max_repos_touched`/`max_claude_tasks` (`sprint_budget` en config) por desconocer una
  dependencia real que el requerimiento no menciona.
- `mcp__graphify__list_prs` / `get_pr_impact` / `triage_prs`: qué ramas/PRs abiertas ya
  tocan la misma zona del grafo. Consultarlo en "Desarrollo en paralelo" (2+ tarjetas en
  Sprint el mismo barrido), antes de lanzar los subagentes, para anticipar choques entre
  tarjetas.
- `mcp__graphify-diff-impact__diff_impact` (`repo_dir_name`, `repo_path`, `base_ref`): dado
  un worktree con cambios ya commiteados, lista qué otros archivos dependen de lo que
  cambió. Es la herramienta de **verificación**, no de descubrimiento — se usa al cierre del
  Sprint para comparar el impacto real contra `## Puntos de impacto detectados` del plan
  (ítems Modificar sin tocar, ítems Verificar sin prueba, o impacto real que el plan no
  anticipó). Correrlo **antes de pushear y cerrar el worktree**; cualquier discrepancia se
  anota en el comentario de cierre para que el desarrollador la revise en "En Desarrollo" —
  nunca bloquea el push ni escribe pruebas automáticamente, solo avisa.

Factory no mantiene el grafo: si alguna vez se activa, se refresca con `graphify extract . --code-only --no-gitignore --no-cluster` (nunca `graphify update .`).

**Si estas tools no están disponibles en la sesión** (graphify no instalado/registrado
en esta máquina o grafo sin generar): saltar el paso
correspondiente sin bloquear nada, dejando una nota breve en el plan/comentario de cierre ("no
se pudo consultar impacto vía graphify — no disponible en esta máquina") en vez de
intentar improvisar un equivalente con Grep/Read. Ningún paso de la máquina de estados
depende de que estas tools existan — son una ayuda, no un requisito.
