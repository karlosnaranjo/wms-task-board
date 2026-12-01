# Parámetros comunes de los scripts de pruebas por tarjeta (FAC-01, FAC-02, ...).
# PLAN_WT: id del worktree de la tarjeta (obligatorio), ej. FAC-01-297-base-repos-docker.
# Base para --targeted: archivo bases/<PLAN_WT>.<repo> (lo escribe el orquestador al arrancar) o PLAN_BASE_<REPO>.
# Los node_modules de back/front viven en volúmenes compartidos factory_est01_*; correr --install tras cambiar dependencias.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PLAN_WT="${PLAN_WT:-${EST_WT:-}}"
[ -n "$PLAN_WT" ] || { echo "falta PLAN_WT=<id del worktree> (ej. PLAN_WT=FRM-01-82-disenador-formularios)"; exit 2; }
EST_WT="$PLAN_WT"
SHORT=$(echo "$PLAN_WT" | cut -d- -f1,2 | tr -d '-' | tr 'A-Z' 'a-z')   # fac01, fac02…
VOLS="${VOLS:-est01}"
LOCK=$ROOT/.dev-wt/.locks/heavy-tests.lock
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
base_of() { local v="PLAN_BASE_$(echo "$1" | tr a-z A-Z)"; if [ -n "${!v:-}" ]; then echo "${!v}"; else cat "$HERE/bases/$PLAN_WT.$1" 2>/dev/null || echo origin/main; fi; }
mkdir -p "$(dirname "$LOCK")"
. "$HERE/_heavy.sh"   # cupos de máquina + --detach/--wait
