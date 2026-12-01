#!/usr/bin/env bash
# Pruebas del task-board de las tarjetas por plan (PLAN_WT): unittest de Python (biblioteca estándar), sin contenedor.
# Corre en el worktree .dev-wt/<PLAN_WT>/task-board. Candado global de pruebas (DEC-005).
# Uso: taskboard-test.sh "<patrón unittest, ej. test_queue_cycle*.py>" | --agent "<patrón>" | --check | --cmd "<sh>"
set -euo pipefail
. "$(dirname "$0")/_env.sh"
heavy_dispatch "$@"   # --detach/--wait: ver _heavy.sh
WT=$ROOT/.dev-wt/$EST_WT/task-board
[ -d "$WT" ] || { echo "no existe el worktree $WT"; exit 2; }
MODE=unit
case "${1:-}" in --agent|--cmd|--check) MODE="${1#--}"; shift;; esac
PAT="${1:-}"
case "$MODE" in
  unit)  [ -n "$PAT" ] || { echo "falta patrón (nunca la suite completa)"; exit 2; }
         CMD="python3 -m unittest discover -s tasks/_scripts/tests -p '$PAT'" ;;
  agent) [ -n "$PAT" ] || { echo "falta patrón (nunca la suite completa)"; exit 2; }
         CMD="python3 -m unittest discover -s agent/tests -t . -p '$PAT'" ;;
  check) CMD="python3 -m compileall -q tasks/_scripts agent .claude/skills && python3 .claude/skills/kanban-orchestrator/scripts/check_docs_size.py" ;;
  cmd)   CMD="$PAT" ;;
esac
heavy_run bash -c "cd '$WT' && $CMD"
