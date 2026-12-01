#!/usr/bin/env bash
# sync_server.sh <server_dir>
#
# Fase 4 de /deploy-test: deja `<deploy_pruebas.server.remote_path>/<server_dir>` en el
# servidor de pruebas exactamente en origin/develop. Usa checkout -B + reset --hard (no
# pull) porque develop se publica con force push y cualquier consumidor del runtime de
# pruebas por clon suele exigir que su `git merge --ff-only origin/develop` sea trivial —
# con reset --hard nunca falla por eso.
#
# Idempotente: reejecutarlo es seguro. Lee host/user/clave/ruta de config.local.json vía
# deploy_config.py — nada hardcodeado.
set -euo pipefail

SERVER_DIR="${1:?Uso: sync_server.sh <server_dir>}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Config primero (falla limpio con mensaje + exit != 0 si deploy_pruebas no está configurado;
# un fallo dentro de <(...) no dispararía set -e, por eso se captura aparte).
DC_RC=0
SRV_OUT="$(python3 "$SCRIPT_DIR/deploy_config.py" server)" || DC_RC=$?
[ "$DC_RC" -eq 3 ] && exit 3   # pruebas omitidas por el perfil (mensaje ya impreso por deploy_config.py)
[ "$DC_RC" -ne 0 ] && exit 1
INTEGRATION_BRANCH="$(python3 "$SCRIPT_DIR/../../kanban-orchestrator/scripts/project_stages.py" integration-branch)" || {
    echo "ERROR: no se pudo resolver la rama de integración del perfil." >&2
    exit 1
}
mapfile -t SRV <<<"$SRV_OUT"
HOST="${SRV[0]}"; USER_="${SRV[1]}"; KEY="${SRV[2]}"; REMOTE_PATH="${SRV[3]}"

REMOTE_SHA="$(ssh -o BatchMode=yes -o ConnectTimeout=15 -i "$KEY" "$USER_@$HOST" \
    "set -e
     cd '$REMOTE_PATH/$SERVER_DIR'
     git fetch origin --prune --quiet
     git checkout -B '$INTEGRATION_BRANCH' 'origin/$INTEGRATION_BRANCH' --quiet
     git reset --hard 'origin/$INTEGRATION_BRANCH' --quiet
     git rev-parse HEAD")"

echo "RESULT server_dir=$SERVER_DIR sha=${REMOTE_SHA:0:8} status=ok"

# Comprobaciones configuradas (environments.test.checks): una por línea; la primera que falle => exit 4.
CHECKS_OUT="$(python3 "$SCRIPT_DIR/deploy_config.py" checks)" || exit 1
while IFS= read -r CHECK_CMD; do
    [ -z "$CHECK_CMD" ] && continue
    if ssh -o BatchMode=yes -o ConnectTimeout=15 -i "$KEY" "$USER_@$HOST" \
        "cd '$REMOTE_PATH/$SERVER_DIR' && $CHECK_CMD" >/dev/null 2>&1; then
        echo "CHECK ok $CHECK_CMD"
    else
        echo "CHECK fail $CHECK_CMD"
        echo "RESULT server_dir=$SERVER_DIR status=checks_failed"
        exit 4
    fi
done <<<"$CHECKS_OUT"
