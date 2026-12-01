#!/usr/bin/env bash
# worktree_status.sh <plan-id-slug> | --all
#
# Reporta el estado de los worktrees de Sprint: por cada uno, rama, HEAD, si
# tiene cambios sin commitear, y si la rama ya existe en origin (y si el HEAD local
# coincide con origin, o le lleva commits de ventaja). Nunca modifica nada — es lo que
# el agente usa para decidir si un worktree se puede borrar con remove_worktree.sh.
#
# <plan-id-slug>  : solo los worktrees de esa tarjeta (bajo <wtroot>/<plan-id-slug>/*).
# --all           : todos los worktrees de todas las tarjetas bajo <wtroot>.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ARG="${1:?Uso: worktree_status.sh <plan-id-slug> | --all}"
WT_ROOT="$(python3 "$SCRIPT_DIR/sprint_config.py" wtroot)"

report_one() {
    local plan="$1" repo="$2" wt="$3"
    [ -e "$wt/.git" ] || return 0   # no es un worktree real (ej. borrado a mano) — en un
                                     # worktree ".git" es un ARCHIVO (gitdir link), no un dir
    local branch head dirty pushed ahead
    branch="$(git -C "$wt" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
    head="$(git -C "$wt" rev-parse --short HEAD 2>/dev/null || echo '?')"
    dirty="no"
    [ -n "$(git -C "$wt" status --porcelain 2>/dev/null)" ] && dirty="yes"
    if git -C "$wt" rev-parse --verify --quiet "origin/$branch" >/dev/null 2>&1; then
        pushed="yes"
        ahead="$(git -C "$wt" rev-list --count "origin/$branch..HEAD" 2>/dev/null || echo '?')"
    else
        pushed="no"
        ahead="-"
    fi
    echo "WORKTREE plan=$plan repo=$repo path=$wt branch=$branch head=$head dirty=$dirty pushed_to_origin=$pushed commits_ahead_of_origin=$ahead"
}

if [ "$ARG" = "--all" ]; then
    [ -d "$WT_ROOT" ] || exit 0
    for plandir in "$WT_ROOT"/*/; do
        [ -d "$plandir" ] || continue
        plan="$(basename "$plandir")"
        for repodir in "$plandir"*/; do
            [ -d "$repodir" ] || continue
            report_one "$plan" "$(basename "$repodir")" "${repodir%/}"
        done
    done
else
    plandir="$WT_ROOT/$ARG"
    if [ ! -d "$plandir" ]; then
        echo "SIN_WORKTREES plan=$ARG"
        exit 0
    fi
    for repodir in "$plandir"/*/; do
        [ -d "$repodir" ] || continue
        report_one "$ARG" "$(basename "$repodir")" "${repodir%/}"
    done
fi
