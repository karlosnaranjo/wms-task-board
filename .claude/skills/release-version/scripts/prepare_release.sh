#!/usr/bin/env bash
# prepare_release.sh <ruta_worktree> <version X.Y.Z>
#
# Fase 6 de /release-version: deja el release COMMITEADO y TAGGEADO en local, sin push.
# Debe correrse en el worktree de liberación, DESPUÉS de version_tool.py apply y
# changelog_tool.py insert.
#
# Guards:
#  - Solo opera bajo .release-wt (jamás el checkout del desarrollador).
#  - Cada archivo de versión contiene la versión objetivo; el CHANGELOG tiene ## [ver].
#  - El tag v<ver> no existe (local ni remoto) — salvo idempotencia (ver abajo).
#  - git add SOLO de los archivos de versión y el changelog declarados en config
#    (nunca -A); si queda cualquier otro cambio tras el add → exit 2.
#
# Idempotente: si HEAD ya es el commit "release(<repo>): v<ver>" y el tag local apunta
# a HEAD, no repite nada y reporta status=prepared.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./_lib.sh
source "$SCRIPT_DIR/_lib.sh"

WT="${1:?Uso: prepare_release.sh <ruta_worktree> <version>}"
V="${2:?Uso: prepare_release.sh <ruta_worktree> <version>}"
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "ERROR: '$V' no es SemVer X.Y.Z (sin v)." >&2; exit 1; }
TAG="v$V"

assert_release_worktree "$WT"
cd "$WT"
REPO_NAME="$(basename "$WT")"
MSG="release($REPO_NAME): v$V"

# Metadatos del repo desde la config
META="$(python3 "$SCRIPT_DIR/release_config.py" repos | awk -F'\t' -v r="$REPO_NAME" '$1==r')"
[ -n "$META" ] || { echo "ERROR: $REPO_NAME no está en liberar_version.releasable_repos." >&2; exit 1; }
VERSION_FILES="$(echo "$META" | cut -f3)"
CHANGELOG="$(echo "$META" | cut -f4)"

# Idempotencia: ¿ya está preparado este mismo release?
if [ "$(git log -1 --pretty=%s)" = "$MSG" ] && \
   git rev-parse --verify --quiet "refs/tags/$TAG" >/dev/null && \
   [ "$(git rev-parse "$TAG^{commit}")" = "$(git rev-parse HEAD)" ]; then
    echo "RESULT repo=$REPO_NAME sha=$(git rev-parse --short HEAD) tag=$TAG status=prepared (ya estaba preparado)"
    exit 0
fi

# Guards de contenido
IFS=',' read -ra VF <<<"$VERSION_FILES"
for f in "${VF[@]}"; do
    grep -Fq "\"version\": \"$V\"" "$f" || {
        echo "ERROR: $f no contiene la versión $V — ¿corrió version_tool.py apply?" >&2
        exit 5
    }
done
grep -Fq "## [$V]" "$CHANGELOG" || {
    echo "ERROR: $CHANGELOG no tiene la sección ## [$V] — ¿corrió changelog_tool.py insert?" >&2
    exit 5
}

# Guards de tag
if git rev-parse --verify --quiet "refs/tags/$TAG" >/dev/null; then
    echo "ERROR: el tag $TAG ya existe en local y no apunta a un release preparado de esta corrida. Si es residuo de una corrida fallida, bórralo (git tag -d $TAG) tras verificarlo (Fase 3 del skill)." >&2
    exit 5
fi
if [ -n "$(run_git git ls-remote origin "refs/tags/$TAG")" ]; then
    echo "ERROR: el tag $TAG ya existe en origin de $REPO_NAME — esta versión ya fue publicada (o el número está ocupado). La Fase 3 del skill decide si es un skip idempotente o requiere revisión." >&2
    exit 5
fi

# Add selectivo — nunca -A
ADD_LIST=("${VF[@]}" "$CHANGELOG")
git add -- "${ADD_LIST[@]}"

# Nada fuera de la lista puede quedar modificado/sin trackear
UNEXPECTED="$(git status --porcelain | grep -v -F -f <(printf '%s\n' "${ADD_LIST[@]}") || true)"
if [ -n "$UNEXPECTED" ]; then
    echo "ERROR: hay cambios fuera de los archivos del release — no se commitea nada:" >&2
    echo "$UNEXPECTED" >&2
    exit 2
fi

git commit --quiet -m "$MSG"
git tag -a "$TAG" -m "Release $TAG"

echo "RESULT repo=$REPO_NAME sha=$(git rev-parse --short HEAD) tag=$TAG status=prepared"
