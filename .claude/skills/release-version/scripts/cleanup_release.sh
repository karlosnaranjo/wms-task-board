#!/usr/bin/env bash
# cleanup_release.sh [--status | --tags <X.Y.Z>]
#
# Fase 0 (auto-saneamiento), Fase 8 (limpieza) y cierre del modo dry-run de
# /release-version.
#
#   --status        : lista los worktrees de liberación existentes (y tags locales v*
#                     que no están en origin) sin tocar nada.
#   --tags <X.Y.Z>  : borra el tag LOCAL vX.Y.Z en cada repo liberable, SOLO si ese
#                     tag no existe en origin (residuo de un dry-run o corrida
#                     fallida). Jamás toca tags remotos.
#   (sin arg)       : elimina TODOS los worktrees bajo <worktree_root> y hace prune.
#
# Nunca toca ramas, refs remotas ni el checkout del desarrollador.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./_lib.sh
source "$SCRIPT_DIR/_lib.sh"

MODE="${1:-clean}"
WT_ROOT="$(python3 "$SCRIPT_DIR/release_config.py" wtroot)"

if [ "$MODE" = "--tags" ]; then
    V="${2:?Uso: cleanup_release.sh --tags <X.Y.Z>}"
    [[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "ERROR: '$V' no es SemVer X.Y.Z (sin v)." >&2; exit 1; }
    TAG="v$V"
    while IFS=$'\t' read -r NAME REPO_PATH _REST; do
        if git -C "$REPO_PATH" rev-parse --verify --quiet "refs/tags/$TAG" >/dev/null; then
            if [ -z "$(run_git git -C "$REPO_PATH" ls-remote origin "refs/tags/$TAG")" ]; then
                git -C "$REPO_PATH" tag -d "$TAG" >/dev/null
                echo "TAG_LOCAL_BORRADO repo=$NAME tag=$TAG"
            else
                echo "TAG_CONSERVADO repo=$NAME tag=$TAG (existe en origin: es una liberación real)"
            fi
        fi
    done < <(python3 "$SCRIPT_DIR/release_config.py" repos)
    exit 0
fi

while IFS=$'\t' read -r NAME REPO_PATH _REST; do
    WT="$WT_ROOT/$NAME"
    REGISTERED="$(git -C "$REPO_PATH" worktree list --porcelain | grep -A0 "^worktree $WT\$" || true)"
    if [ "$MODE" = "--status" ]; then
        if [ -n "$REGISTERED" ] || [ -d "$WT" ]; then
            SHA="$(git -C "$WT" rev-parse --short HEAD 2>/dev/null || echo '-')"
            MSG="$(git -C "$WT" log -1 --pretty=%s 2>/dev/null || echo '-')"
            echo "WORKTREE repo=$NAME wt=$WT head=$SHA last_commit=\"$MSG\""
        fi
        # Tags locales v* que no existen en origin (posibles residuos de corridas fallidas)
        for t in $(git -C "$REPO_PATH" tag -l 'v*'); do
            if [ -z "$(run_git git -C "$REPO_PATH" ls-remote origin "refs/tags/$t")" ]; then
                echo "TAG_LOCAL_SIN_REMOTO repo=$NAME tag=$t"
            fi
        done
    else
        if [ -n "$REGISTERED" ] || [ -d "$WT" ]; then
            git -C "$REPO_PATH" worktree remove --force "$WT" 2>/dev/null || true
            git -C "$REPO_PATH" worktree prune 2>/dev/null || true
            rm -rf "$WT"
            echo "LIMPIO repo=$NAME wt=$WT"
        fi
    fi
done < <(python3 "$SCRIPT_DIR/release_config.py" repos)

if [ "$MODE" != "--status" ]; then
    rmdir "$WT_ROOT" 2>/dev/null || true
fi
