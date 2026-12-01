#!/usr/bin/env bash
# Pruebas del back de las tarjetas por plan (PLAN_WT) (contenedor wms-back, node_modules en volumen wms_<est0N>_back_node_modules).
# Candado global de pruebas (DEC-005), máximo 20 min. PLAN_WT=<id worktree> elige el worktree (por defecto el compartido).
# Uso: back-test.sh "<patrones jest>" | --e2e "<patrones>" | --targeted | --cmd "<sh>" | --install
set -euo pipefail
. "$(dirname "$0")/_env.sh"
heavy_dispatch "$@"   # --detach/--wait: ver _heavy.sh
WT=$ROOT/.dev-wt/$EST_WT/back
VOL=wms_${VOLS}_back_node_modules
ENVF=$ROOT/back/.env
MODE=unit
case "${1:-}" in --e2e|--install|--cmd|--targeted|--check) MODE="${1#--}"; shift;; esac
PAT="${1:-}"
GITPREP="for i in 1 2 3 4 5; do apk add --no-cache git >/dev/null 2>&1 && break; sleep 5; done; command -v git >/dev/null || { echo SIN_GIT; exit 9; }; git config --global --add safe.directory '*'"
case "$MODE" in
  unit) [ -n "$PAT" ] || { echo "falta patrón (nunca la suite completa)"; exit 2; }
        CMD="npx jest --runInBand --forceExit $PAT" ;;   # sin tsc: el typecheck va en --check/--targeted, una vez al final
  check) CMD="$GITPREP; npx tsc --noEmit -p tsconfig.build.json" ;;
  e2e) [ -n "$PAT" ] || { echo "falta patrón (nunca la suite completa)"; exit 2; }
       CMD="npx jest --config test/jest-e2e.json --runInBand --forceExit $PAT" ;;
  targeted) CMD="$GITPREP; npx tsc --noEmit -p tsconfig.build.json && npx jest --runInBand --forceExit --changedSince=$(base_of back) --passWithNoTests" ;;
  install) CMD="npm ci --no-audit --no-fund" ;;
  cmd) CMD="$PAT" ;;
esac
heavy_run docker run --rm --name ${SHORT}-back-$$ --network wms_default \
  -v "$WT":/app -v "$VOL":/app/node_modules --env-file "$ENVF" \
  -v $ROOT/back/.git:$ROOT/back/.git:ro \
  -e DB_HOST=postgres -e DB_PORT=5432 -e TEST_DB_HOST=postgres -e TEST_DB_PORT=5432 \
  -w /app wms-back sh -c "$CMD"
