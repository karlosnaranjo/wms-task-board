# _lib.sh — común a los scripts de /release-version. Se hace `source`, no se ejecuta.
#
# Regla dura del skill: NINGUNA salida puede contener URLs de remote (algunos repos de
# este proyecto pueden llevar un token/PAT embebido en su origin). Todo comando que
# hable con origin debe pasar por run_git, que filtra tokens y credenciales de
# stdout+stderr.

declare -x GIT_TERMINAL_PROMPT=0

redact() {
    sed -E \
        -e 's#(github_pat_|ghp_|gho_|ghs_|ghu_)[A-Za-z0-9_]+#***PAT***#g' \
        -e 's#(https?://)[^@[:space:]/]+@#\1***@#g'
}

# Ejecuta un comando redactando su salida. Preserva el exit code real.
run_git() {
    local rc=0
    "$@" 2>&1 | redact || rc=${PIPESTATUS[0]}
    return $rc
}

# Guard: la ruta dada debe ser un worktree de liberación (.release-wt), nunca el
# checkout del desarrollador.
assert_release_worktree() {
    case "$1" in
        */.release-wt/*) ;;
        *) echo "ERROR: guard — $1 no es un worktree de liberación (.release-wt); este script jamás opera sobre el checkout del desarrollador." >&2
           exit 5 ;;
    esac
}
