#!/usr/bin/env bash
# publish_release.sh <ruta_worktree> <version X.Y.Z> <base_sha> [--dry-run]
#
# Fase 7 de /release-version: publica UN repo ya preparado — push de main y del tag,
# con verificación. Debe correrse SOLO cuando TODOS los repos participantes quedaron
# status=prepared (prepare_release.sh).
#
# --dry-run: ejecuta TODOS los guards y chequeos reales (worktree preparado, fetch,
# base intacta, tag remoto libre) y sustituye los push por `git push --dry-run`
# (contacta origin y valida credenciales/fast-forward SIN mover ninguna ref).
# No cambia nada ni en origin ni en local. status=dry-run-ok.
#
#  - JAMÁS force push: la ref destino refs/heads/main y la ausencia de --force están
#    cableadas aquí; si el push no es fast-forward, falla (exit 7) y el skill decide.
#  - El tag se pushea SOLO después de confirmar la rama.
#  - Verificación final: ls-remote main == HEAD local, tag remoto == tag local (exit 6).
#  - Idempotente: si main/tag ya estaban pusheados con estos mismos SHAs, los push son
#    no-op y la verificación pasa.
#
# base_sha = SHA de origin/main sobre el que se construyó el worktree (lo imprimió
# check_release.sh). Si origin/main ya no está ahí (ni en nuestro HEAD), alguien pushó
# en medio → exit 7 sin tocar nada.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./_lib.sh
source "$SCRIPT_DIR/_lib.sh"

WT="${1:?Uso: publish_release.sh <ruta_worktree> <version> <base_sha> [--dry-run]}"
V="${2:?Uso: publish_release.sh <ruta_worktree> <version> <base_sha> [--dry-run]}"
BASE_SHA="${3:?Uso: publish_release.sh <ruta_worktree> <version> <base_sha> [--dry-run]}"
DRY_RUN=0
[ "${4:-}" = "--dry-run" ] && DRY_RUN=1
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "ERROR: '$V' no es SemVer X.Y.Z (sin v)." >&2; exit 1; }
TAG="v$V"

assert_release_worktree "$WT"
cd "$WT"
REPO_NAME="$(basename "$WT")"
HEAD_SHA="$(git rev-parse HEAD)"

# Guards: el worktree está realmente preparado
[ "$(git log -1 --pretty=%s)" = "release($REPO_NAME): v$V" ] || {
    echo "ERROR: guard — HEAD de $WT no es el commit de release de v$V; corre prepare_release.sh primero." >&2
    exit 5
}
git rev-parse --verify --quiet "refs/tags/$TAG" >/dev/null || {
    echo "ERROR: guard — no existe el tag local $TAG." >&2
    exit 5
}
[ "$(git rev-parse "$TAG^{commit}")" = "$HEAD_SHA" ] || {
    echo "ERROR: guard — el tag $TAG no apunta a HEAD." >&2
    exit 5
}

if ! run_git git fetch origin --quiet; then
    echo "ERROR: $REPO_NAME no pudo hacer fetch a origin." >&2
    exit 10
fi

REMOTE_MAIN="$(git ls-remote origin refs/heads/main | cut -f1)"
if [ "$DRY_RUN" -eq 1 ]; then
    if [ "$REMOTE_MAIN" != "$BASE_SHA" ] && [ "$REMOTE_MAIN" != "$HEAD_SHA" ]; then
        echo "ERROR (dry-run): origin/main de $REPO_NAME se movió desde la preparación (esperado ${BASE_SHA:0:10}, ahora ${REMOTE_MAIN:0:10}). En una liberación real habría que reconstruir sobre el main nuevo." >&2
        exit 7
    fi
    if ! run_git git push --dry-run origin HEAD:refs/heads/main; then
        echo "ERROR (dry-run): el push de main sería rechazado en $REPO_NAME (¿credenciales, permisos, non-fast-forward?)." >&2
        exit 7
    fi
    REMOTE_TAG="$(git ls-remote origin "refs/tags/$TAG" | grep -v '\^{}' | cut -f1 || true)"
    if [ -n "$REMOTE_TAG" ] && [ "$REMOTE_TAG" != "$(git rev-parse "$TAG")" ]; then
        echo "ERROR (dry-run): el tag $TAG ya existe en origin con otro contenido — revisión humana." >&2
        exit 8
    fi
    if [ -z "$REMOTE_TAG" ] && ! run_git git push --dry-run origin "refs/tags/$TAG"; then
        echo "ERROR (dry-run): el push del tag $TAG sería rechazado en $REPO_NAME." >&2
        exit 7
    fi
    echo "RESULT repo=$REPO_NAME would_push_main=${HEAD_SHA:0:10} would_push_tag=$TAG status=dry-run-ok"
    exit 0
fi

if [ "$REMOTE_MAIN" = "$HEAD_SHA" ]; then
    echo "-- main ya estaba publicado con este release (reanudación)."
elif [ "$REMOTE_MAIN" = "$BASE_SHA" ]; then
    if ! run_git git push origin HEAD:refs/heads/main --quiet; then
        echo "ERROR: push de main rechazado en $REPO_NAME (probable non-fast-forward: alguien pushó entre el fetch y el push). NUNCA se fuerza — el skill hará como máximo UN reintento reconstruyendo sobre el nuevo origin/main (Fase 7)." >&2
        exit 7
    fi
else
    echo "ERROR: origin/main de $REPO_NAME se movió desde la preparación (esperado ${BASE_SHA:0:10}, ahora ${REMOTE_MAIN:0:10}). No se pushea: hay que reconstruir el release sobre el main nuevo (Fase 7 del skill, un solo reintento)." >&2
    echo "-- Commits nuevos en origin/main desde la base:"
    git log --oneline "$BASE_SHA..$REMOTE_MAIN" 2>/dev/null || true
    exit 7
fi

REMOTE_TAG="$(git ls-remote origin "refs/tags/$TAG" | grep -v '\^{}' | cut -f1 || true)"
LOCAL_TAG="$(git rev-parse "$TAG")"
if [ -z "$REMOTE_TAG" ]; then
    if ! run_git git push origin "refs/tags/$TAG" --quiet; then
        echo "ERROR: push del tag $TAG falló en $REPO_NAME (main SÍ quedó publicado). Reejecuta este script para completar." >&2
        exit 6
    fi
elif [ "$REMOTE_TAG" != "$LOCAL_TAG" ]; then
    echo "ERROR: el tag $TAG ya existe en origin con otro contenido (${REMOTE_TAG:0:10} != ${LOCAL_TAG:0:10}) — revisión humana." >&2
    exit 8
fi

# Verificación final
VER_MAIN="$(git ls-remote origin refs/heads/main | cut -f1)"
VER_TAG="$(git ls-remote origin "refs/tags/$TAG" | grep -v '\^{}' | cut -f1 || true)"
[ "$VER_MAIN" = "$HEAD_SHA" ] || {
    echo "ERROR: verificación post-push falló en $REPO_NAME (origin/main ${VER_MAIN:0:10} != local ${HEAD_SHA:0:10})." >&2
    exit 6
}
[ "$VER_TAG" = "$LOCAL_TAG" ] || {
    echo "ERROR: verificación del tag falló en $REPO_NAME." >&2
    exit 6
}

echo "RESULT repo=$REPO_NAME main_sha=${HEAD_SHA:0:10} tag=$TAG status=pushed"
