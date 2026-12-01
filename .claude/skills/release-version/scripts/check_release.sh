#!/usr/bin/env bash
# check_release.sh <ruta_repo> <rama1> [rama2...]
# check_release.sh <ruta_repo> --readonly
#
# Fase 2 de /release-version: preflight de UN repo + construcción del worktree de
# liberación con los merges reales. NO commitea, NO pushea, NO toca el checkout del
# desarrollador (todo ocurre en un worktree detached bajo .release-wt/).
#
#  - Working tree del clone limpio (exit 2)
#  - fetch a origin (exit 10 si no hay red/credenciales)
#  - origin/main y origin/<rama> existen (exit 3)
#  - main local NO adelantado/divergente de origin/main (exit 7; estar detrás es OK)
#  - Rama ya contenida en origin/main → se salta su merge (aviso, no error)
#  - Crea (recreándolo desde cero) el worktree detached en <worktree_root>/<repo>
#    sobre origin/main y hace ahí los merges --no-ff en el orden dado.
#    Conflicto → lista archivos en U, aborta el merge y exit 4 (el worktree QUEDA
#    para que la Fase 2b pueda trabajar sobre él).
#  - Vuelca commits entrantes + diffstat por rama (insumo del changelog, Fase 4).
#
# Modo --readonly: solo crea el worktree detached sobre origin/main, sin merges ni
# validaciones de ramas. Se usa para el repo que participa en la versión unificada sin
# tener ramas propias que liberar (solo recibe versión, changelog, commit y tag).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./_lib.sh
source "$SCRIPT_DIR/_lib.sh"

REPO_PATH="${1:?Uso: check_release.sh <ruta_repo> <rama...> | <ruta_repo> --readonly}"
shift
[ "$#" -ge 1 ] || { echo "ERROR: falta al menos una rama (o --readonly)" >&2; exit 1; }

READONLY=0
if [ "$1" = "--readonly" ]; then
    READONLY=1
else
    BRANCHES=("$@")
fi

cd "$REPO_PATH"
REPO_NAME="$(basename "$REPO_PATH")"
WT_ROOT="$(python3 "$SCRIPT_DIR/release_config.py" wtroot)"
WT="$WT_ROOT/$REPO_NAME"

# Las carpetas de worktrees del flujo (.dev-wt de las tarjetas, .release-wt) viven dentro del
# checkout y salen como "sin seguimiento": no son cambios del desarrollador, no bloquean la liberación.
DIRTY="$(git status --porcelain | grep -vE '^\?\? \.(dev|release)-wt/?$' || true)"
if [ "$READONLY" -eq 0 ] && [ -n "$DIRTY" ]; then
    echo "ERROR: $REPO_NAME tiene cambios sin commitear — resuélvelos antes de liberar." >&2
    exit 2
fi

if ! run_git git fetch origin --prune --tags --quiet; then
    echo "ERROR: $REPO_NAME no pudo hacer fetch a origin (¿red/credenciales?)." >&2
    exit 10
fi

git rev-parse --verify --quiet origin/main >/dev/null || {
    echo "ERROR: $REPO_NAME no tiene origin/main." >&2
    exit 3
}

# Recrear el worktree desde cero (estado determinista en cada corrida)
mkdir -p "$WT_ROOT"
git worktree remove --force "$WT" 2>/dev/null || true
git worktree prune 2>/dev/null || true
rm -rf "$WT"
git worktree add --detach --quiet "$WT" origin/main
BASE_SHA="$(git rev-parse origin/main)"

if [ "$READONLY" -eq 1 ]; then
    echo "RESULT repo=$REPO_NAME wt=$WT base_sha=$BASE_SHA status=readonly"
    exit 0
fi

for b in "${BRANCHES[@]}"; do
    git rev-parse --verify --quiet "origin/$b" >/dev/null || {
        echo "ERROR: la rama $b no existe en origin de $REPO_NAME." >&2
        exit 3
    }
done

# main local adelantado o divergente = trabajo local nunca pusheado → parar.
if git rev-parse --verify --quiet refs/heads/main >/dev/null; then
    read -r AHEAD _BEHIND <<<"$(git rev-list --left-right --count main...origin/main)"
    if [ "$AHEAD" -gt 0 ]; then
        echo "ERROR: el main LOCAL de $REPO_NAME tiene $AHEAD commit(s) que no están en origin/main. Liberar desde origin/main los ignoraría en silencio — publica o descarta ese trabajo local primero." >&2
        exit 7
    fi
fi

echo "== $REPO_NAME =="
MERGED=()
SKIPPED=()
for b in "${BRANCHES[@]}"; do
    if git merge-base --is-ancestor "origin/$b" origin/main; then
        echo "-- $b ya está contenida en origin/main: se salta su merge (el repo igual participa en la versión)."
        SKIPPED+=("$b")
        continue
    fi
    # -m explícito: en detached HEAD el mensaje por defecto sería "into HEAD"
    if ! git -C "$WT" merge --no-ff --quiet -m "Merge branch '$b' into main" "origin/$b" >/dev/null 2>&1; then
        echo "-- CONFLICTO al mergear $b sobre origin/main en el worktree de liberación:" >&2
        git -C "$WT" diff --name-only --diff-filter=U >&2 || true
        git -C "$WT" merge --abort 2>/dev/null || true
        echo "ERROR: conflicto en $REPO_NAME con la rama $b — la rama quedó desactualizada respecto a main. El skill puede ponerla al día o resolver el conflicto (Fase 2b), previa confirmación del usuario. Ni main ni el checkout fueron modificados; el worktree queda en $WT." >&2
        exit 4
    fi
    MERGED+=("$b")
done

# Insumo de la Fase 4 (changelog): commits entrantes + diffstat por rama
for b in "${BRANCHES[@]}"; do
    echo "---- commits de $b (origin/main..origin/$b):"
    git log --no-merges --pretty='%h %s' "origin/main..origin/$b" || true
    echo "---- diffstat de $b:"
    git diff --stat "origin/main...origin/$b" || true
done

MERGED_CSV="$(IFS=,; echo "${MERGED[*]:-}")"
SKIPPED_CSV="$(IFS=,; echo "${SKIPPED[*]:-}")"
# base_sha completo: publish_release.sh lo compara por igualdad exacta con origin/main
echo "RESULT repo=$REPO_NAME wt=$WT base_sha=$BASE_SHA merged=${MERGED_CSV:--} skipped=${SKIPPED_CSV:--} status=ready"
