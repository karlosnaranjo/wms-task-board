#!/usr/bin/env bash
# rebuild_develop.sh <ruta_repo> <base_ref> <rama1> [rama2...]
#
# Fase 3 de /deploy-test: (re)construye develop en UN repo y la publica.
#   develop = base_ref + merge --no-ff de cada rama (en el orden dado)
#   base_ref es origin/main ("recrear", comportamiento histórico) u origin/develop
#   ("construir sobre el actual") — decidido en la Fase 1b cuando develop ya existía.
#   push con --force-with-lease y refspec explícito develop:develop
#
# Guards:
#  - La rama destino está fijada a "develop" dentro del script; no es parametrizable.
#  - Aborta si el working tree no está limpio.
#  - Aborta si base_ref no existe en origin.
#  - Backup local develop-backup-<fecha> desde origin/develop antes de tocar nada (si existía).
#  - Si un merge falla: aborta el merge, restaura develop local al estado previo y NO pushea.
#  - Verifica tras el push que el SHA local == SHA en origin.
#
# Debe correrse SOLO después de que check_repo.sh pasó (con el MISMO base_ref) en
# TODOS los repos afectados.
set -euo pipefail

REPO_PATH="${1:?Uso: rebuild_develop.sh <ruta_repo> <base_ref> <rama...>}"
BASE_REF="${2:?Uso: rebuild_develop.sh <ruta_repo> <base_ref> <rama...>}"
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
TARGET_BRANCH="$INTEGRATION_BRANCH"   # rama de integración del perfil (develop sin perfil); no parametrizable por argumento

cd "$REPO_PATH" || { echo "ERROR: no existe el repo $REPO_PATH." >&2; exit 1; }
REPO_NAME="$(basename "$REPO_PATH")"

if [ -n "$(git status --porcelain)" ]; then
    echo "ERROR: $REPO_NAME tiene cambios sin commitear." >&2
    exit 2
fi

ORIG_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
git fetch origin --prune --quiet

git rev-parse --verify --quiet "$BASE_REF" >/dev/null || {
    echo "ERROR: $REPO_NAME no tiene $BASE_REF (¿se eligió construir sobre origin/$INTEGRATION_BRANCH pero este repo nunca tuvo esa rama?)." >&2
    exit 3
}
for b in "${BRANCHES[@]}"; do
    git rev-parse --verify --quiet "origin/$b" >/dev/null || {
        echo "ERROR: la rama $b no existe en origin de $REPO_NAME." >&2
        exit 3
    }
done

# Estado previo + backup
HAD_DEVELOP=0
OLD_SHA="-"
BACKUP_BRANCH="-"
if git rev-parse --verify --quiet "origin/$TARGET_BRANCH" >/dev/null; then
    HAD_DEVELOP=1
    OLD_SHA="$(git rev-parse "origin/$TARGET_BRANCH")"
    BACKUP_BRANCH="$INTEGRATION_BRANCH-backup-$(date +%Y%m%d-%H%M)"
    git branch -f "$BACKUP_BRANCH" "origin/$TARGET_BRANCH"
fi

restore_on_failure() {
    git merge --abort 2>/dev/null || true
    if [ "$HAD_DEVELOP" -eq 1 ]; then
        git checkout -B "$TARGET_BRANCH" "origin/$TARGET_BRANCH" --quiet 2>/dev/null || true
    fi
    git checkout "$ORIG_BRANCH" --quiet 2>/dev/null || true
    echo "ERROR: fallo en $REPO_NAME — $INTEGRATION_BRANCH local restaurado, NO se hizo push." >&2
}
trap restore_on_failure ERR

# (Re)construcción
git checkout -B "$TARGET_BRANCH" "$BASE_REF" --quiet
for b in "${BRANCHES[@]}"; do
    git merge --no-ff --no-edit "origin/$b" --quiet
done

# Guard final antes de publicar
[ "$(git rev-parse --abbrev-ref HEAD)" = "$TARGET_BRANCH" ] || {
    echo "ERROR: guard — la rama actual no es $TARGET_BRANCH; no se pushea." >&2
    exit 5
}

if [ "$HAD_DEVELOP" -eq 1 ]; then
    git push --force-with-lease origin "$TARGET_BRANCH:$TARGET_BRANCH" --quiet
else
    git push -u origin "$TARGET_BRANCH:$TARGET_BRANCH" --quiet
fi

NEW_SHA="$(git rev-parse "$TARGET_BRANCH")"
REMOTE_SHA="$(git ls-remote origin "refs/heads/$TARGET_BRANCH" | cut -f1)"
[ "$NEW_SHA" = "$REMOTE_SHA" ] || {
    echo "ERROR: verificación post-push falló en $REPO_NAME (local $NEW_SHA != origin $REMOTE_SHA)." >&2
    exit 6
}

trap - ERR
# Volver a la rama en la que estaba el desarrollador
git checkout "$ORIG_BRANCH" --quiet 2>/dev/null || true

echo "RESULT repo=$REPO_NAME base=$BASE_REF old_sha=${OLD_SHA:0:8} new_sha=${NEW_SHA:0:8} backup=$BACKUP_BRANCH branches=${BRANCHES[*]} status=ok"
