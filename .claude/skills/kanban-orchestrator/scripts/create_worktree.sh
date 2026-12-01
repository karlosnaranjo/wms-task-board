#!/usr/bin/env bash
# create_worktree.sh <repo> <plan-id-slug> [<base_ref>]
#
# Paso 1 de "Sprint" (requiere sprint_execution.flags.enabled=true en config.local.json,
# apagado por defecto en este proyecto). Crea, resume o reabre el worktree dedicado de una
# tarjeta para un repo afectado, con su rama feature/<plan-id-slug>. Idempotente en los tres
# casos, nunca destruye trabajo en curso:
#   - status=existing  → el worktree ya está activo en esa ruta con esa rama (resumiendo
#     un barrido anterior interrumpido). No toca nada.
#   - status=reopened  → la rama YA EXISTE (un Sprint anterior la creó y pusheó, y su
#     worktree se borró al terminar — ver finish_worktree.sh) pero no tiene worktree
#     activo. Se adjunta un worktree nuevo a esa rama existente — NUNCA se recrea con
#     `-b`, perdería el historial ya commiteado/pusheado. <base_ref> se ignora en este caso.
#     Es el camino que usa la corrección de hilos de error cuando el checkout compartido
#     no sirve (otra rama activa, o cambios sin commitear del desarrollador).
#   - status=created   → la rama no existe todavía; se crea nueva desde <base_ref> (por
#     defecto origin/main — pasar explícitamente otra rama base si algún repo real de este
#     proyecto usa una convención distinta, documentándolo en REPOS.md).
#   - Si la ruta ya existe en disco pero no es un worktree registrado de esta rama →
#     ABORTA (exit 5); un humano debe revisar, este script nunca pisa una carpeta ambigua.
#
# Salida: una línea `RESULT repo=<repo> worktree=<ruta> branch=<rama> sha=<sha>
# status=created|existing|reopened` — el agente la usa para comentar la tarjeta. `sha` es
# la base aplicada cuando status=created, o el HEAD actual del worktree/rama en los otros
# dos casos.
#
# Exit codes:
#   1 uso incorrecto
#   2 <base_ref> no existe en origin tras el fetch (solo aplica a status=created)
#   5 la ruta del worktree ya existe pero no corresponde a esta rama (conflicto real,
#     requiere revisión humana — nunca se resuelve solo)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

REPO="${1:?Uso: create_worktree.sh <repo> <plan-id-slug> [<base_ref>]}"
PLAN="${2:?Uso: create_worktree.sh <repo> <plan-id-slug> [<base_ref>]}"
BASE_REF="${3:-origin/main}"
BRANCH="feature/$PLAN"

case "$BASE_REF" in
    origin/*) ;;
    *) echo "ERROR: <base_ref> debe tener la forma origin/<rama> (recibido: '$BASE_REF')." >&2; exit 1 ;;
esac

REPO_PATH="$(python3 "$SCRIPT_DIR/sprint_config.py" repo-path "$REPO")"
WT_ROOT="$(python3 "$SCRIPT_DIR/sprint_config.py" wtroot)"
WT="$WT_ROOT/$PLAN/$REPO"

mkdir -p "$WT_ROOT/$PLAN"

REGISTERED="$(git -C "$REPO_PATH" worktree list --porcelain | grep -A0 "^worktree $WT\$" || true)"

if [ -n "$REGISTERED" ] || [ -d "$WT" ]; then
    if [ -z "$REGISTERED" ]; then
        echo "ERROR: $WT existe en disco pero no está registrado como worktree de $REPO_PATH — revisión manual necesaria (¿carpeta residual?)." >&2
        exit 5
    fi
    CURRENT_BRANCH="$(git -C "$WT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
    if [ "$CURRENT_BRANCH" != "$BRANCH" ]; then
        echo "ERROR: $WT ya existe pero está en la rama '$CURRENT_BRANCH', no en la esperada '$BRANCH' — revisión manual necesaria." >&2
        exit 5
    fi
    SHA="$(git -C "$WT" rev-parse --short HEAD)"
    echo "RESULT repo=$REPO worktree=$WT branch=$BRANCH sha=$SHA status=existing"
    exit 0
fi

# La rama ya existe (un Sprint anterior ya la creó y pusheó) pero no tiene worktree activo:
# reabrirla — NUNCA crearla de nuevo con -b, perdería el historial ya pusheado.
if git -C "$REPO_PATH" show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git -C "$REPO_PATH" worktree add --quiet "$WT" "$BRANCH"
    SHA="$(git -C "$WT" rev-parse --short HEAD)"
    echo "RESULT repo=$REPO worktree=$WT branch=$BRANCH sha=$SHA status=reopened"
    exit 0
fi

git -C "$REPO_PATH" fetch origin --quiet "${BASE_REF#origin/}"
if ! git -C "$REPO_PATH" rev-parse --verify --quiet "$BASE_REF" >/dev/null; then
    echo "ERROR: $BASE_REF no existe en $REPO tras el fetch." >&2
    exit 2
fi

SHA="$(git -C "$REPO_PATH" rev-parse --short "$BASE_REF")"
git -C "$REPO_PATH" worktree add --quiet "$WT" -b "$BRANCH" "$BASE_REF"

echo "RESULT repo=$REPO worktree=$WT branch=$BRANCH sha=$SHA status=created"
