#!/usr/bin/env bash
# cleanup_worktrees.sh
#
# Saneamiento global de los worktrees de Sprint, a través de todas las
# tarjetas. Con el flujo normal (finish_worktree.sh al terminar cada Sprint o corrección
# de error), un worktree vive solo minutos/horas — si aparece uno más viejo, es casi
# siempre un barrido interrumpido a medias (crash, corte), no uso normal. Por eso este
# script, a diferencia de un saneamiento de un solo uso (ej. el de los skills de release/
# build, cuyos worktrees son deterministas y de un solo uso), es conservador y nunca borra
# nada por su cuenta — un worktree "viejo" puede tener trabajo real sin terminar. Solo:
#   - hace `git worktree prune` en cada repo que tenga algún worktree de Sprint (limpia
#     registros cuya carpeta ya no existe, ej. borrada a mano),
#   - reporta el estado de todos los worktrees vivos (delega en worktree_status.sh --all)
#     para que el agente decida cuáles borrar con remove_worktree.sh.
#
# Nunca borra un worktree con trabajo — para eso está remove_worktree.sh, con sus propios
# guards de "limpio y ya pusheado" o --force explícito.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WT_ROOT="$(python3 "$SCRIPT_DIR/sprint_config.py" wtroot)"
if [ ! -d "$WT_ROOT" ]; then
    echo "SIN_WORKTREES wtroot=$WT_ROOT"
    exit 0
fi

declare -A SEEN_REPOS
for plandir in "$WT_ROOT"/*/; do
    [ -d "$plandir" ] || continue
    for repodir in "$plandir"*/; do
        [ -d "$repodir" ] || continue
        repo="$(basename "$repodir")"
        if [ -z "${SEEN_REPOS[$repo]:-}" ]; then
            SEEN_REPOS[$repo]=1
            repo_path="$(python3 "$SCRIPT_DIR/sprint_config.py" repo-path "$repo" 2>/dev/null || true)"
            if [ -n "$repo_path" ]; then
                git -C "$repo_path" worktree prune 2>/dev/null || true
            fi
        fi
    done
done

bash "$SCRIPT_DIR/worktree_status.sh" --all
