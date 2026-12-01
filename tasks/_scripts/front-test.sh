#!/usr/bin/env bash
# Pruebas del front de las tarjetas por plan (PLAN_WT) (contenedor wms-front, volumen wms_<est0N>_front_node_modules).
# Candado global de pruebas (DEC-005), máximo 20 min. PLAN_WT=<id worktree> elige el worktree.
# Uso: front-test.sh "<patrones vitest>" | --targeted | --cmd "<sh>" | --install
set -euo pipefail
. "$(dirname "$0")/_env.sh"
heavy_dispatch "$@"   # --detach/--wait: ver _heavy.sh
WT=$ROOT/.dev-wt/$EST_WT/front
VOL=wms_${VOLS}_front_node_modules
MODE=unit
case "${1:-}" in --install|--cmd|--targeted|--check) MODE="${1#--}"; shift;; esac
PAT="${1:-}"
GITPREP="for i in 1 2 3 4 5; do apk add --no-cache git >/dev/null 2>&1 && break; sleep 5; done; command -v git >/dev/null || { echo SIN_GIT; exit 9; }; git config --global --add safe.directory '*'"
case "$MODE" in
  unit) [ -n "$PAT" ] || { echo "falta patrón (nunca la suite completa)"; exit 2; }
        CMD="npx vitest run $PAT" ;;   # sin tsc ni lint: van en --check/--targeted, una vez al final
  check) CMD="npx tsc -b --noEmit && npm run lint" ;;
  targeted) CMD="$GITPREP; npx tsc -b --noEmit && npx vitest run --changed=$(base_of front) && npm run lint" ;;
  install) CMD="npm ci --no-audit --no-fund" ;;
  cmd) CMD="$PAT" ;;
esac
heavy_run docker run --rm --name ${SHORT}-front-$$ \
  -v "$WT":/app -v "$VOL":/app/node_modules \
  -v $ROOT/front/.git:$ROOT/front/.git:ro \
  -w /app wms-front sh -c "$CMD"
