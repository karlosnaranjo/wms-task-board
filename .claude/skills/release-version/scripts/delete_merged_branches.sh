#!/usr/bin/env bash
# delete_merged_branches.sh [--dry-run] <rama...>
#
# Borrado OPCIONAL de ramas ya incorporadas a la rama principal, tras una liberación
# verificada. Solo actúa si el perfil lo habilita (release.delete_merged_branches=true;
# ver release_settings.py). Sin el interruptor no toca nada.
#
# Por cada repo liberable y cada rama dada, solo se borra si:
#   - existe en origin,
#   - su nombre empieza por feature/ o fix/,
#   - no es la rama principal ni la de integración (project_stages.py),
#   - origin/<rama> es ancestro de origin/<principal> (ya fusionada).
# El borrado remoto es `git push origin --delete` (sin force); el local, `git branch -d`
# (nunca -D) y solo si existe y ningún worktree la tiene en uso. Nunca toca tags.
#
# Salida: BRANCH_DELETED / BRANCH_KEPT / WOULD_DELETE (con --dry-run) / BRANCH_DELETE skipped.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./_lib.sh
source "$SCRIPT_DIR/_lib.sh"
STAGES="$SCRIPT_DIR/../../kanban-orchestrator/scripts/project_stages.py"

DRY=0
BRANCHES=()
for a in "$@"; do
    case "$a" in
        --dry-run) DRY=1 ;;
        -*) echo "ERROR: opción desconocida '$a'. Uso: delete_merged_branches.sh [--dry-run] <rama...>" >&2; exit 1 ;;
        *) BRANCHES+=("$a") ;;
    esac
done
[ "${#BRANCHES[@]}" -gt 0 ] || { echo "Uso: delete_merged_branches.sh [--dry-run] <rama...>" >&2; exit 1; }

ENABLED="$(python3 "$SCRIPT_DIR/release_settings.py" delete-branches)" || exit $?
if [ "$ENABLED" != "true" ]; then
    echo "BRANCH_DELETE skipped (delete_merged_branches=false)"
    exit 0
fi

MAIN="$(python3 "$STAGES" main-branch)"
INTEG="$(python3 "$STAGES" integration-branch)"

while IFS=$'\t' read -r NAME REPO_PATH _REST; do
    run_git git -C "$REPO_PATH" fetch origin >/dev/null || { echo "ERROR: fetch falló en $NAME" >&2; continue; }
    for B in "${BRANCHES[@]}"; do
        case "$B" in feature/*|fix/*) ;; *) echo "BRANCH_KEPT repo=$NAME branch=$B (no es feature/ ni fix/)"; continue ;; esac
        if [ "$B" = "$MAIN" ] || [ "$B" = "$INTEG" ]; then
            echo "BRANCH_KEPT repo=$NAME branch=$B (rama protegida)"; continue
        fi
        git check-ref-format --branch "$B" >/dev/null 2>&1 || { echo "BRANCH_KEPT repo=$NAME branch=$B (nombre inválido)"; continue; }
        git -C "$REPO_PATH" rev-parse --verify --quiet "refs/remotes/origin/$B" >/dev/null || continue
        if ! git -C "$REPO_PATH" merge-base --is-ancestor "origin/$B" "origin/$MAIN" 2>/dev/null; then
            echo "BRANCH_KEPT repo=$NAME branch=$B (no fusionada)"; continue
        fi
        if [ "$DRY" = "1" ]; then
            echo "WOULD_DELETE repo=$NAME branch=$B"; continue
        fi
        run_git git -C "$REPO_PATH" push origin --delete "$B" >/dev/null || { echo "ERROR: no se pudo borrar origin/$B en $NAME" >&2; continue; }
        if git -C "$REPO_PATH" rev-parse --verify --quiet "refs/heads/$B" >/dev/null \
           && ! git -C "$REPO_PATH" worktree list --porcelain | grep -qx "branch refs/heads/$B"; then
            git -C "$REPO_PATH" branch -d "$B" >/dev/null 2>&1 || echo "BRANCH_LOCAL_KEPT repo=$NAME branch=$B (git branch -d la rechazó)"
        fi
        echo "BRANCH_DELETED repo=$NAME branch=$B"
    done
done < <(python3 "$SCRIPT_DIR/release_config.py" repos)
