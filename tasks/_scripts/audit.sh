#!/usr/bin/env bash
# Auditoría de la ejecución de tarjetas. Reporta contenedores de prueba y cuánto llevan, tareas IN_PROGRESS,
# minutos sin cambios y worktrees. Nunca detiene nada por su cuenta.
# Uso: audit.sh [prefijo de plan, ej. FAC-01]  (por defecto, todos los planes en tasks/)
set -uo pipefail
TB="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROOT="$(dirname "$TB")"
now=$(date +%s)
PFX="${1:-}"
echo "== $(date '+%Y-%m-%d %H:%M')"
echo "-- contenedores de prueba (nombre *-back-* / *-front-*):"
found=0
for id in $(docker ps -q --filter name=-back- --filter name=-front- 2>/dev/null); do
  started=$(docker inspect "$id" --format '{{.State.StartedAt}}')
  mins=$(( (now - $(date -d "$started" +%s)) / 60 ))
  name=$(docker inspect "$id" --format '{{.Name}}')
  flag=""; [ "$mins" -ge 15 ] && flag="  <<< POSIBLE CUELGUE (>=15 min)"
  echo "   $name ${mins} min$flag"; found=1
done
[ $found -eq 0 ] && echo "   (ninguno)"
echo "-- tareas en curso:"
grep -l "^Status: IN_PROGRESS" $TB/tasks/${PFX}*/TASK-*.md 2>/dev/null | sort -u | sed "s#$TB/tasks/##" | cut -c1-80 | sed 's/^/   /'
for d in $TB/tasks/${PFX}*/; do
  [ -d "$d" ] || continue
  case "$(basename "$d")" in _*) continue;; esac
  n=$(ls $d/TASK-*.md 2>/dev/null | wc -l); r=$(grep -l '^Status: READY_FOR_REVIEW\|^Status: DONE' $d/TASK-*.md 2>/dev/null | wc -l)
  echo "   $(basename $d): $r/$n listas"
done
age() { echo $(( (now - $(stat -c %Y "$1")) / 60 )); }
last=$(ls -t $TB/tasks/${PFX}*/TASK-*.md 2>/dev/null | head -1); [ -n "$last" ] && echo "-- minutos sin cambios en tareas: $(age "$last")"
for wt in $ROOT/.dev-wt/${PFX}*/; do
  [ -d "$wt" ] || continue
  for r in back front; do
    [ -d "$wt$r" ] || continue
    lc=$(git -C "$wt$r" log -1 --format=%ct 2>/dev/null || echo "$now")
    dirty=$(git -C "$wt$r" status --porcelain 2>/dev/null | wc -l)
    newest=$(find "$wt$r/src" "$wt$r/test" -type f -newermt "-10 minutes" 2>/dev/null | head -1)
    act="sin archivos tocados en 10 min"; [ -n "$newest" ] && act="actividad reciente"
    echo "   $(basename $wt)/$r: último commit hace $(( (now - lc) / 60 )) min, $dirty sin commitear, $act"
  done
done
