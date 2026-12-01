# Cupos de pruebas pesadas a nivel de MÁQUINA + modo --detach/--wait (se carga desde _env.sh).
# Misma copia en once11/task-board y factory/task-board (y la lógica equivalente está en suite_runner.py de los tres
# proyectos, incluido enpiso-task-board): si se corrige aquí, copiar a los otros.
#
# Por qué (medido en los logs de las colas, 2026-11-13): las tres colas (ENPISO, ONCE, FACTORY) comparten CPU y 16 GB de RAM
# pero cada proyecto tenía su propio candado, así que corrían suites a la vez (carga 19) y los tests daban timeout. Además
# el comando de Bash de una sesión muere a los 600 s y los scripts esperaban hasta 1800 s de candado + 1200 s de corrida:
# cada corrida lenta moría sin resultado y se relanzaba igual (~6 veces por tarjeta en ONCE).
#
# Protocolo:
#   <script> [modo] "<patrón>"                 primer plano; tope total FG_BUDGET (540 s = espera de cupo + corrida)
#   <script> --detach [modo] "<patrón>"        lanza en segundo plano y devuelve enseguida "DETACHED id=<id>"
#   <script> --wait <id> [segundos]            espera hasta 540 s; imprime la cola del log; EXIT=<n> si ya terminó,
#                                              o STILL_RUNNING (código 75) → volver a llamar con el mismo id
# Códigos: 75 = sin cupo / aún corriendo; 124 = superó el tope de la corrida.
HEAVY_DIR="${QUEUE_HEAVY_DIR:-$HOME/.cache/queue_guard/heavy}"
HEAVY_SLOTS="${QUEUE_HEAVY_SLOTS:-2}"
FG_BUDGET="${TEST_FG_BUDGET:-540}"
RUN_TIMEOUT="${TEST_RUN_TIMEOUT:-1200}"
HEAVY_RESULTS="$ROOT/.dev-wt/.suite-results"
mkdir -p "$HEAVY_DIR" "$HEAVY_RESULTS"

acquire_heavy_slot() {   # acquire_heavy_slot <segundos máx.>  → deja el cupo tomado en el fd 9 (se libera al terminar el proceso)
  local deadline=$((SECONDS + $1)) i
  while :; do
    for i in $(seq 0 $((HEAVY_SLOTS - 1))); do
      exec 9>"$HEAVY_DIR/slot-$i.lock"
      if flock -n 9; then return 0; fi
    done
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 3
  done
}

heavy_run() {   # heavy_run <comando…>: toma un cupo de máquina y corre el comando con tope; reemplaza al viejo `exec flock … timeout …`
  local t0=$SECONDS left rc
  acquire_heavy_slot "$FG_BUDGET" || {
    echo "BUSY: sin cupo de pruebas tras ${FG_BUDGET}s (hay otras suites corriendo en la máquina). Relanza con --detach y espera con --wait <id>; no repitas el mismo comando en primer plano."
    exit 75; }
  left=$((FG_BUDGET - (SECONDS - t0))); [ "$left" -gt "$RUN_TIMEOUT" ] && left=$RUN_TIMEOUT
  [ -n "${HEAVY_CHILD:-}" ] && left=$RUN_TIMEOUT          # en segundo plano solo manda el tope de la corrida
  [ "$left" -lt 60 ] && left=60
  set +e; timeout --kill-after=30 "$left" "$@"; rc=$?; set -e
  if { [ "$rc" = 124 ] || [ "$rc" = 137 ]; } && [ -z "${HEAVY_CHILD:-}" ]; then
    echo "TIMEOUT: la corrida superó ${left}s en primer plano. Relánzala con --detach y espera con --wait <id>; no la repitas igual en primer plano."
  fi
  exit "$rc"
}

heavy_dispatch() {   # llamar al inicio de cada *-test.sh con "$@": atiende --detach y --wait (no vuelve) o no hace nada
  local script="$0" id log exitf waited=0 max
  case "${1:-}" in
    --detach)
      shift
      id="$(date +%H%M%S)-$$"; log="$HEAVY_RESULTS/$id.log"; exitf="$HEAVY_RESULTS/$id.exit"
      setsid nohup env HEAVY_CHILD=1 TEST_FG_BUDGET=3000 PLAN_WT="$PLAN_WT" EXITF="$exitf" \
        bash -c '"$0" "$@"; echo $? > "$EXITF"' "$script" "$@" > "$log" 2>&1 < /dev/null &
      echo "DETACHED id=$id log=$log"
      echo "Espera con: PLAN_WT=$PLAN_WT $(basename "$script") --wait $id   (repite la llamada mientras diga STILL_RUNNING)"
      exit 0 ;;
    --wait)
      shift; id="${1:?falta el id}"; max="${2:-540}"; [ "$max" -gt 540 ] && max=540
      log="$HEAVY_RESULTS/$id.log"; exitf="$HEAVY_RESULTS/$id.exit"
      [ -f "$log" ] || { echo "no existe la corrida $id"; exit 2; }
      while [ ! -f "$exitf" ] && [ "$waited" -lt "$max" ]; do sleep 5; waited=$((waited + 5)); done
      tail -n 60 "$log"
      if [ -f "$exitf" ]; then echo "EXIT=$(cat "$exitf")"; exit "$(cat "$exitf")"; fi
      echo "STILL_RUNNING id=$id — vuelve a llamar con --wait $id"; exit 75 ;;
  esac
}
