#!/usr/bin/env bash
# remove_worktree.sh <plan-id-slug> [--repo <repo>] [--force]
#
# Elimina el/los worktree(s) de Sprint de una tarjeta — normalmente tras que la
# tarjeta salió con éxito de "Por Probar" (su rama ya quedó integrada en la rama de
# integración), o si el sprint se cancela/reprioriza antes de llegar ahí.
#
# Por defecto, SOLO elimina un worktree si está limpio (sin cambios sin commitear) Y su
# HEAD ya existe en origin/<rama> (el trabajo no se pierde: ya está respaldado en el
# remoto). Si no se cumple alguna condición, aborta con exit 4 y reporta qué falta —
# nunca destruye trabajo no respaldado sin que alguien lo pida explícitamente.
#
# --force        : elimina igual, aunque esté sucio o sin pushear (usar solo tras
#                  confirmación humana explícita de que el sprint se cancela/descarta).
# --repo <repo>  : solo ese repo de la tarjeta, en vez de todos los que tenga.
#
# Exit codes:
#   1 uso incorrecto
#   3 --repo pedido no tiene worktree para esta tarjeta
#   4 worktree sucio o sin pushear y no se pasó --force
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PLAN="${1:?Uso: remove_worktree.sh <plan-id-slug> [--repo <repo>] [--force]}"
shift
ONLY_REPO=""
FORCE=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --repo) ONLY_REPO="${2:?--repo requiere un nombre de repo}"; shift 2 ;;
        --force) FORCE=1; shift ;;
        *) echo "ERROR: argumento desconocido '$1'." >&2; exit 1 ;;
    esac
done

WT_ROOT="$(python3 "$SCRIPT_DIR/sprint_config.py" wtroot)"
PLAN_DIR="$WT_ROOT/$PLAN"

if [ ! -d "$PLAN_DIR" ]; then
    echo "SIN_WORKTREES plan=$PLAN"
    exit 0
fi

FOUND_REQUESTED=0
for repodir in "$PLAN_DIR"/*/; do
    [ -d "$repodir" ] || continue
    repo="$(basename "$repodir")"
    wt="${repodir%/}"
    if [ -n "$ONLY_REPO" ] && [ "$repo" != "$ONLY_REPO" ]; then
        continue
    fi
    FOUND_REQUESTED=1

    repo_path="$(python3 "$SCRIPT_DIR/sprint_config.py" repo-path "$repo")"
    branch="$(git -C "$wt" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
    dirty="$(git -C "$wt" status --porcelain 2>/dev/null || true)"
    pushed_ok=0
    if git -C "$wt" rev-parse --verify --quiet "origin/$branch" >/dev/null 2>&1; then
        head="$(git -C "$wt" rev-parse HEAD)"
        remote_head="$(git -C "$wt" rev-parse "origin/$branch")"
        [ "$head" = "$remote_head" ] && pushed_ok=1
    fi

    if [ "$FORCE" -ne 1 ] && { [ -n "$dirty" ] || [ "$pushed_ok" -ne 1 ]; }; then
        dirty_label="no"; [ -n "$dirty" ] && dirty_label="yes"
        pushed_label="no"; [ "$pushed_ok" -eq 1 ] && pushed_label="yes"
        echo "ERROR: $wt no se eliminó — dirty=$dirty_label head_matches_origin=$pushed_label. Usa --force solo tras confirmación humana explícita de que se descarta." >&2
        exit 4
    fi

    git -C "$repo_path" worktree remove --force "$wt" 2>/dev/null || rm -rf "$wt"
    git -C "$repo_path" worktree prune 2>/dev/null || true
    echo "ELIMINADO plan=$PLAN repo=$repo worktree=$wt"
done

if [ -n "$ONLY_REPO" ] && [ "$FOUND_REQUESTED" -ne 1 ]; then
    echo "ERROR: repo '$ONLY_REPO' no tiene worktree para la tarjeta $PLAN." >&2
    exit 3
fi

rmdir "$PLAN_DIR" 2>/dev/null || true
