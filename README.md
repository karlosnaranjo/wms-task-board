# task-board de WMS

Repo de **coordinación** de WMS: planes, tareas, QA, decisiones y el orquestador de desarrollo dirigido por Kanban
(skill `kanban-orchestrator`, comando `/kanban`). No contiene código de producto. Recorre el tablero **"WMS 3PL"**
(board 4) del admin de Kreanet. Reglas en [CLAUDE.md](CLAUDE.md); flujo por columna en `docs/`. El motor
(skills, scripts, docs de flujo) viene de Factory con `engine_sync.py` (`docs/motor-comun.md`).

## Montar el workspace en otra máquina

Los tres repos son hermanos dentro de una carpeta `wms/` que **no** es un repo git:

```bash
mkdir wms && cd wms
git clone git@gh-karlosnaranjo-wms-back-rw:karlosnaranjo/wms-back.git back
git clone git@gh-karlosnaranjo-wms-front-rw:karlosnaranjo/wms-front.git front
git clone git@gh-karlosnaranjo-wms-task-board-rw:karlosnaranjo/wms-task-board.git task-board
cp task-board/CLAUDE.workspace.md CLAUDE.md
cp task-board/workspace/docker-compose.yml .
mkdir -p docker && cp task-board/workspace/node-dev.Dockerfile docker/
mkdir -p .claude && ln -s ../task-board/workspace/.claude/commands .claude/commands
ln -s ../task-board/workspace/.claude/agents .claude/agents
cp task-board/workspace/.claude/settings.json .claude/settings.json     # hook: modelo obligatorio de los agentes
ln -s task-board/tasks tasks                                            # el runner busca tasks/ en la raíz
cp back/.env.example back/.env && cp front/.env.example front/.env
cp task-board/config.example.json task-board/config.local.json          # completar token, developer.user_id y ids (kanban_api.py board|tags)
mkdir -p context                                                        # contexto no versionado (KREANET_BASE.md, KB_EXTENSIONES.md, GLOSARIO_INGLES.md)
docker compose up -d
```

Validar el enlace con el tablero: `python3 tasks/_scripts/kanban_api.py profile validate` (desde `task-board/`, ruta
real `.claude/skills/kanban-orchestrator/scripts/kanban_api.py`). `config.local.json` lleva el token y **no se versiona**.
