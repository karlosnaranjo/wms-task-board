#!/usr/bin/env bash
# finish_worktree.sh <repo> <plan-id-slug>
#
# Cierre normal de un worktree de Sprint: pushea la rama a origin y borra el
# worktree en el mismo paso. Nunca toca el checkout compartido del repo — la rama queda
# definitiva en origin para que el desarrollador la revise cuando quiera con su propio
# `git checkout` (necesario para probarla de verdad si el stack de desarrollo monta los
# repos de servicio como volúmenes en vivo; el worktree aislado nunca sirve para eso).
#
# Usado:
#   - al terminar la ejecución automática de un Sprint (todas las tareas 100% + validación
#     de regresión resuelta), antes de generar los documentos de QA;
#   - tras corregir un hilo de error en un worktree reabierto (create_worktree.sh
#     status=reopened), para volver a dejarlo pusheado y sin worktree.
#
# Es una rama de un solo escritor mientras dura la fase automática, así que el push
# siempre debería ser fast-forward — nunca se fuerza.
#
# Exit codes:
#   1 uso incorrecto, o no existe worktree para ese repo+tarjeta
#   6 el push fue rechazado (alguien más avanzó esa rama — inusual, investigar
#     manualmente; nunca forzar)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

REPO="${1:?Uso: finish_worktree.sh <repo> <plan-id-slug>}"
PLAN="${2:?Uso: finish_worktree.sh <repo> <plan-id-slug>}"
BRANCH="feature/$PLAN"

WT_ROOT="$(python3 "$SCRIPT_DIR/sprint_config.py" wtroot)"
WT="$WT_ROOT/$PLAN/$REPO"

if [ ! -e "$WT/.git" ]; then
    echo "ERROR: no existe worktree en $WT para repo=$REPO plan=$PLAN." >&2
    exit 1
fi

CURRENT_BRANCH="$(git -C "$WT" rev-parse --abbrev-ref HEAD)"
if [ "$CURRENT_BRANCH" != "$BRANCH" ]; then
    echo "ERROR: $WT está en la rama '$CURRENT_BRANCH', no en la esperada '$BRANCH'." >&2
    exit 1
fi

if ! git -C "$WT" push --quiet -u origin "$BRANCH"; then
    echo "ERROR: push de $BRANCH a origin rechazado — inusual en una rama de un solo escritor. Revisar manualmente, nunca forzar." >&2
    exit 6
fi

SHA="$(git -C "$WT" rev-parse --short HEAD)"
echo "PUSHED repo=$REPO branch=$BRANCH sha=$SHA"

bash "$SCRIPT_DIR/remove_worktree.sh" "$PLAN" --repo "$REPO"
