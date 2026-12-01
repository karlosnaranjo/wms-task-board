#!/usr/bin/env bash
# check_repo.sh <ruta_repo> <base_ref> <rama1> [rama2...]
#
# Fase 2 de /deploy-test: validación previa de un repo, SIN tocar develop ni pushear.
#  - Working tree limpio (exit 2)
#  - base_ref y rama(s) existen en origin (exit 3)
#  - Si base_ref es origin/main: muestra los commits de origin/$INTEGRATION_BRANCH que se
#    perderán al recrearla desde origin/main (comportamiento histórico).
#    Si base_ref es origin/$INTEGRATION_BRANCH: confirma que no se pierde nada (modo aditivo,
#    Fase 1b — "construir sobre el develop actual").
#  - Merge de ensayo en un worktree temporal desechable, partiendo de base_ref
#    (conflicto → exit 4)
#
# Solo lectura sobre el repo real: el ensayo ocurre en un git worktree aparte que se
# elimina siempre al salir.
set -euo pipefail

REPO_PATH="${1:?Uso: check_repo.sh <ruta_repo> <base_ref> <rama...>}"
BASE_REF="${2:?Uso: check_repo.sh <ruta_repo> <base_ref> <rama...>}"
shift 2
[ "$#" -ge 1 ] || { echo "ERROR: falta al menos una rama" >&2; exit 1; }
BRANCHES=("$@")

# Preflight: deploy_pruebas debe estar configurado (si no, mensaje claro + exit 1, sin tocar nada)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Preflight de despliegue: exit 3 = pruebas omitidas por el perfil (el mensaje ya salió por stderr).
DC_RC=0
python3 "$SCRIPT_DIR/deploy_config.py" repos >/dev/null || DC_RC=$?
[ "$DC_RC" -eq 3 ] && exit 3
[ "$DC_RC" -ne 0 ] && exit 1
INTEGRATION_BRANCH="$(python3 "$SCRIPT_DIR/../../kanban-orchestrator/scripts/project_stages.py" integration-branch)" || {
    echo "ERROR: no se pudo resolver la rama de integración del perfil." >&2
    exit 1
}

cd "$REPO_PATH" || { echo "ERROR: no existe el repo $REPO_PATH." >&2; exit 1; }
REPO_NAME="$(basename "$REPO_PATH")"

if [ -n "$(git status --porcelain)" ]; then
    echo "ERROR: $REPO_NAME tiene cambios sin commitear — resuélvelos antes de desplegar." >&2
    exit 2
fi

git fetch origin --prune --quiet

git rev-parse --verify --quiet "$BASE_REF" >/dev/null || {
    echo "ERROR: $REPO_NAME no tiene $BASE_REF." >&2
    exit 3
}
for b in "${BRANCHES[@]}"; do
    git rev-parse --verify --quiet "origin/$b" >/dev/null || {
        echo "ERROR: la rama $b no existe en origin de $REPO_NAME." >&2
        exit 3
    }
done

echo "== $REPO_NAME (base: $BASE_REF) =="
if [ "$BASE_REF" = "origin/main" ]; then
    if git rev-parse --verify --quiet origin/$INTEGRATION_BRANCH >/dev/null; then
        LOST="$(git log --oneline origin/main..origin/$INTEGRATION_BRANCH)"
        if [ -n "$LOST" ]; then
            echo "-- Commits de origin/$INTEGRATION_BRANCH que se DESCARTARÁN (recuperables desde sus ramas feature):"
            echo "$LOST"
        else
            echo "-- origin/$INTEGRATION_BRANCH no tiene commits propios sobre origin/main (nada que perder)."
        fi
    else
        echo "-- No existe origin/$INTEGRATION_BRANCH: se creará por primera vez."
    fi
else
    echo "-- Construyendo sobre $BASE_REF actual: no se pierde nada, solo se agregan encima ${BRANCHES[*]}."
fi

# Merge de ensayo en worktree temporal (no toca el checkout actual)
TMP_WT="$(mktemp -d "${TMPDIR:-/tmp}/deploycheck-$REPO_NAME.XXXXXX")"
cleanup() {
    cd "$REPO_PATH" 2>/dev/null || true
    git worktree remove --force "$TMP_WT" 2>/dev/null || true
    rm -rf "$TMP_WT" 2>/dev/null || true
}
trap cleanup EXIT

git worktree add --detach --quiet "$TMP_WT" "$BASE_REF"
cd "$TMP_WT"
for b in "${BRANCHES[@]}"; do
    if ! git -c user.name=deploy-check -c user.email=deploy-check@local \
            merge --no-ff --no-edit --quiet "origin/$b" >/dev/null 2>&1; then
        echo "-- CONFLICTO al ensayar el merge de $b sobre $INTEGRATION_BRANCH nuevo (base $BASE_REF):" >&2
        git diff --name-only --diff-filter=U >&2 || true
        git merge --abort 2>/dev/null || true
        echo "ERROR: conflicto en $REPO_NAME con la rama $b — la rama quedó desactualizada respecto a la base ($BASE_REF). El skill puede ponerla al día o resolver el conflicto (Fase 2b), previa confirmación del usuario. La base NO fue modificada." >&2
        exit 4
    fi
done
echo "-- Merge de ensayo OK: $INTEGRATION_BRANCH se construirá desde $BASE_REF y ${BRANCHES[*]} se mergeará(n) encima sin conflictos."
