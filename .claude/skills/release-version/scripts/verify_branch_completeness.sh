#!/usr/bin/env bash
# verify_branch_completeness.sh <rama...>
#
# Auditoría de SOLO LECTURA para /release-version (Fase 1.2 y Fase 8) — y para uso
# standalone: "¿esta tarjeta ya quedó completa en todos los repos donde tiene
# commits?". Para cada rama dada, chequea en TODOS los repos configurados en
# liberar_version.releasable_repos (vía release_config.py repos — mismo orden que usa
# el resto del skill: el orden en que las claves aparecen en config.local.json) si
# origin/<rama> existe y si su tip actual ya es ancestro de origin/main.
#
# Deliberadamente NO lee ningún plan/*.md ni su campo "Repos afectados": ese campo es
# un dato histórico del análisis inicial de la tarjeta, y una rama puede (normalmente)
# recibir commits nuevos después de cerrado el plan (mejoras del desarrollador,
# correcciones de QA vía "Pruebas Erróneas", etc.) en un repo que el plan ni siquiera
# mencionaba. La única fuente de verdad de qué repos participan es la existencia real
# de la rama en cada uno.
#
# Nunca mergea, nunca escribe, nunca toca el checkout ni el working tree de ningún
# repo — solo git fetch (para no auditar contra refs viejas) + lectura.
#
# Salida: una línea por cada rama×repo donde la rama SÍ existe en origin (los repos
# donde no existe no participan, igual que en check_release.sh, y no imprimen fila):
#   RESULT rama=<rama> repo=<repo> existe=true ya_en_main=<true|false> commits_pendientes=<n>
#
# ya_en_main=false es la señal prescriptiva: ese repo DEBE recibir el merge de esa
# rama en la Fase 2 (check_release.sh), sin importar si el plan original lo
# contemplaba o no.
#
# Exit code: 0 siempre que pudo auditar (es informativo, no aborta); 1 en uso
# incorrecto. Un repo al que no se le pudo hacer fetch se reporta en stderr y se
# omite de esa corrida — no se asume nada sobre su estado.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[ "$#" -ge 1 ] || { echo "Uso: verify_branch_completeness.sh <rama...>" >&2; exit 1; }
BRANCHES=("$@")

while IFS=$'\t' read -r NAME REPO_PATH _REST; do
    [ -n "$NAME" ] || continue

    if ! git -C "$REPO_PATH" fetch origin --prune --tags --quiet 2>/dev/null; then
        echo "AVISO: $NAME no pudo hacer fetch a origin — se omite de esta auditoría (¿red/credenciales?)." >&2
        continue
    fi

    for b in "${BRANCHES[@]}"; do
        if ! git -C "$REPO_PATH" rev-parse --verify --quiet "origin/$b" >/dev/null 2>&1; then
            continue
        fi
        if git -C "$REPO_PATH" merge-base --is-ancestor "origin/$b" origin/main 2>/dev/null; then
            echo "RESULT rama=$b repo=$NAME existe=true ya_en_main=true commits_pendientes=0"
        else
            N="$(git -C "$REPO_PATH" rev-list --count "origin/main..origin/$b" 2>/dev/null || echo "?")"
            echo "RESULT rama=$b repo=$NAME existe=true ya_en_main=false commits_pendientes=$N"
        fi
    done
done < <(python3 "$SCRIPT_DIR/release_config.py" repos)
