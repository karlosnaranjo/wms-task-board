#!/usr/bin/env bash
# deploy_production.sh [--confirmed] <server_dir>
#
# Despliega `<environments.production.ssh.remote_path>/<server_dir>` a origin/<rama principal>.
# Exige --confirmed (sin él no abre SSH). Si una comprobación falla, revierte al SHA previo.
# Salidas: 0 ok, 1 error, 3 omitido por el perfil, 4 revertido, 5 falta confirmación,
# 6 la reversa falló. Nunca imprime la clave ni el host.
set -euo pipefail

CONFIRMED=0
if [ "${1:-}" = "--confirmed" ]; then CONFIRMED=1; shift; fi
SERVER_DIR="${1:?Uso: deploy_production.sh [--confirmed] <server_dir>}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PC_RC=0
SRV_OUT="$(python3 "$SCRIPT_DIR/prod_config.py" server)" || PC_RC=$?
if [ "$PC_RC" -eq 3 ]; then
    echo "RESULT server_dir=$SERVER_DIR status=skipped"
    exit 3
fi
[ "$PC_RC" -ne 0 ] && exit 1
MAIN_BRANCH="$(python3 "$SCRIPT_DIR/../../kanban-orchestrator/scripts/project_stages.py" main-branch)" || {
    echo "ERROR: no se pudo resolver la rama principal del perfil." >&2
    exit 1
}
mapfile -t SRV <<<"$SRV_OUT"
HOST="${SRV[0]}"; USER_="${SRV[1]}"; KEY="${SRV[2]}"; REMOTE_PATH="${SRV[3]}"
DIR="$REMOTE_PATH/$SERVER_DIR"

if [ "$CONFIRMED" -ne 1 ]; then
    echo "CONFIRMATION_REQUIRED: el despliegue a producción necesita confirmación explícita (--confirmed)"
    exit 5
fi

rssh() { ssh -o BatchMode=yes -o ConnectTimeout=15 -i "$KEY" "$USER_@$HOST" "$1"; }

OUT="$(rssh "set -e
    cd '$DIR'
    echo \"prev=\$(git rev-parse HEAD)\"
    git fetch origin --prune --quiet
    git checkout -B '$MAIN_BRANCH' 'origin/$MAIN_BRANCH' --quiet
    git reset --hard 'origin/$MAIN_BRANCH' --quiet
    echo \"sha=\$(git rev-parse HEAD)\"" 2>/dev/null)" || {
    echo "ERROR: no se pudo actualizar $SERVER_DIR en el servidor de producción." >&2
    echo "RESULT server_dir=$SERVER_DIR status=error"
    exit 1
}
PREV_SHA="$(sed -n 's/^prev=//p' <<<"$OUT" | tail -n1)"
NEW_SHA="$(sed -n 's/^sha=//p' <<<"$OUT" | tail -n1)"
echo "RESULT server_dir=$SERVER_DIR prev=${PREV_SHA:0:8} sha=${NEW_SHA:0:8} status=deployed"

CHECKS_OUT="$(python3 "$SCRIPT_DIR/prod_config.py" checks)" || exit 1
while IFS= read -r CHECK_CMD; do
    [ -z "$CHECK_CMD" ] && continue
    if rssh "cd '$DIR' && $CHECK_CMD" >/dev/null 2>&1; then
        echo "CHECK ok $CHECK_CMD"
    else
        echo "CHECK fail $CHECK_CMD"
        if rssh "cd '$DIR' && git reset --hard '$PREV_SHA' --quiet" >/dev/null 2>&1; then
            echo "RESULT server_dir=$SERVER_DIR status=rolled_back"
            exit 4
        fi
        echo "RESULT server_dir=$SERVER_DIR status=rollback_failed"
        exit 6
    fi
done <<<"$CHECKS_OUT"
echo "RESULT server_dir=$SERVER_DIR prev=${PREV_SHA:0:8} sha=${NEW_SHA:0:8} status=ok"
