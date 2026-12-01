#!/usr/bin/env python3
"""suite_runner.py — punto de entrada único para correr pruebas (DEC-005).

Por qué existe: antes de esto, cada tarjeta de Sprint corría la suite completa de cada
repo afectado (`npm run test` sin filtrar) antes de generar el documento de QA. A medida
que las suites crecieron, un barrido con varias tarjetas pasaba más tiempo corriendo
pruebas (muchas veces repitiendo lo mismo en tarjetas que no tocaron esa zona) que
desarrollando, y una sola suite colgada (DB caída, sin memoria disponible) podía frenar
todo un barrido sin que nadie lo notara durante horas (incidente real: 2026-10-08,
DIS-01-43, ver DEC-005/feedback). Este script reemplaza TODO comando de prueba directo
(`npm test`, `npx jest`, `npx vitest`) del flujo de orquestación por una única puerta de
entrada con:
  - **candado global**: nunca dos suites corriendo a la vez, de ningún repo — reemplaza
    la "serialización manual entre subagentes" que antes había que coordinar a mano.
  - **chequeo de salud antes de correr**: contenedor de Postgres arriba + memoria
    disponible por encima de un mínimo — un entorno caído se reporta como `env_error`,
    nunca se interpreta como "las pruebas pasaron".
  - **tiempo máximo por repo** (config): una suite colgada se corta, no se queda
    congelando el barrido.
  - **modo `targeted`** (por tarjeta, dentro de SU worktree): solo las pruebas
    relacionadas con lo que cambió esa rama frente a una base — `jest --changedSince`
    (back) o `vitest run --changed` (front). Nunca la suite completa.
  - **modo `full`** (antes de publicar — `/deploy-test` Fase 2c, camino automático "Por
    Probar" del orquestador, o para re-verificar un hilo de error/auditoría ya cerrado):
    la suite completa de un repo, opcionalmente sobre un candidato armado en un worktree
    propio del runner (`--ref` + `--merge`), nunca en el checkout compartido.
  - **`attribute`**: re-corre SOLO los tests que fallaron, contra otra base, para
    clasificar el fallo (de la rama, ya en la base, intermitente) sin tener que repetir
    la suite entera.

Solo stdlib (json/subprocess/argparse/fcntl) — sin dependencias nuevas. Linux/WSL únicamente
(usa `fcntl.flock` y `/proc/meminfo`; no probado en macOS).

Repos cubiertos: `back` (Jest, NestJS) y `front` (Vitest).

Ver "Validación dirigida de pruebas" en SKILL.md del kanban-orchestrator y "Fase 2c" en
SKILL.md de deploy-test para cómo se usa cada modo.
"""
import argparse
import fcntl
import json
import os
import shlex
import subprocess
import sys
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.local.json")
SERVICES_ROOT = os.path.dirname(REPO_ROOT)

# Herramienta de test por repo — fija, no viene de config (son los 3 únicos repos de
# servicio con suite automatizada de este proyecto).
RUNNER_BY_REPO = {"back": "jest", "front": "vitest"}

DEFAULT_TEST_SUITE = {
    "lock_file": ".dev-wt/.locks/heavy-tests.lock",
    "worktree_root": ".dev-wt/.suite",
    "timeout_minutes": {"back": 20, "front": 20},
    "min_available_mb": 1500,
    "memory_wait_minutes": 5,
    "docker": {"required_containers": ["factory-postgres-1"]},
    "maintenance": {"card_id": None, "branch": "fix/mantenimiento-pruebas"},
}


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        die(f"No existe {CONFIG_PATH}. Copia config.example.json a config.local.json.")
    with open(CONFIG_PATH) as f:
        cfg = json.load(f)
    if not cfg.get("repos"):
        die("config.local.json no tiene el mapa 'repos'.")
    ts = dict(DEFAULT_TEST_SUITE)
    ts.update(cfg.get("test_suite", {}))
    # merge superficial de los sub-dicts para no perder defaults si config.local.json
    # solo sobreescribe una clave
    for k in ("timeout_minutes", "docker", "maintenance"):
        merged = dict(DEFAULT_TEST_SUITE[k])
        merged.update(cfg.get("test_suite", {}).get(k, {}))
        ts[k] = merged
    cfg["test_suite"] = ts
    return cfg


def repo_path(cfg, repo):
    if repo not in RUNNER_BY_REPO:
        die(f"'{repo}' no tiene suite automatizada conocida. Repos soportados: {', '.join(RUNNER_BY_REPO)}.")
    if repo not in cfg["repos"]:
        die(f"'{repo}' no está en el mapa 'repos' de config.local.json.")
    path = os.path.join(SERVICES_ROOT, repo)
    if not os.path.isdir(os.path.join(path, ".git")):
        die(f"{repo} no existe como repo git en {path}.")
    return path


def log(msg):
    print(f"[suite_runner] {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Candado global — nunca dos suites a la vez, de ningún repo
# ---------------------------------------------------------------------------

class GlobalLock:
    """Cupo de pruebas pesadas a nivel de MÁQUINA (compartido con los otros proyectos y con los *-test.sh: ver
    tasks/_scripts/_heavy.sh). Hay QUEUE_HEAVY_SLOTS cupos (2 por defecto) en ~/.cache/queue_guard/heavy/."""

    def __init__(self, cfg, wait_minutes=30):
        self.dir = os.environ.get("QUEUE_HEAVY_DIR") or os.path.expanduser("~/.cache/queue_guard/heavy")
        self.slots = int(os.environ.get("QUEUE_HEAVY_SLOTS", "2"))
        os.makedirs(self.dir, exist_ok=True)
        self.wait_s = wait_minutes * 60
        self.fh = None

    def __enter__(self):
        waited = 0
        poll = 5
        warned = False
        while True:
            for i in range(self.slots):
                fh = open(os.path.join(self.dir, f"slot-{i}.lock"), "a+")
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    fh.close()
                    continue
                self.fh = fh
                fh.seek(0)
                fh.truncate()
                fh.write(f"pid={os.getpid()} started={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
                fh.flush()
                return self
            if not warned:
                log("todos los cupos de pruebas de la máquina están ocupados por otras corridas — esperando turno...")
                warned = True
            if waited >= self.wait_s:
                die(f"sin cupo de pruebas tras {self.wait_s // 60} min — abortando (otra suite colgada?).", code=2)
            time.sleep(poll)
            waited += poll

    def __exit__(self, *exc):
        if self.fh:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()


# ---------------------------------------------------------------------------
# Chequeo de salud: contenedor de Postgres arriba + memoria disponible
# ---------------------------------------------------------------------------

def container_running(name):
    try:
        out = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name],
            capture_output=True, text=True, timeout=10,
        )
        return out.returncode == 0 and out.stdout.strip() == "true"
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def available_mb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    kb = int(line.split()[1])
                    return kb // 1024
    except FileNotFoundError:
        pass
    return None  # no se pudo leer (no es Linux) — no bloquea, pero no se confía ciegamente


def check_health(cfg, wait=True):
    """Devuelve (ok: bool, reason: str|None)."""
    ts = cfg["test_suite"]
    for name in ts["docker"]["required_containers"]:
        if not container_running(name):
            return False, (
                f"el contenedor '{name}' no está corriendo — levantar el stack: "
                f"`docker compose up -d` desde la raíz del workspace."
            )

    min_mb = ts["min_available_mb"]
    mb = available_mb()
    if mb is None:
        return True, None  # no se pudo medir; no se bloquea por esto
    if mb >= min_mb:
        return True, None
    if not wait:
        return False, f"memoria disponible {mb} MB < mínimo {min_mb} MB."

    wait_s = ts["memory_wait_minutes"] * 60
    waited = 0
    poll = 15
    log(f"memoria disponible {mb} MB < mínimo {min_mb} MB — esperando hasta {ts['memory_wait_minutes']} min...")
    while waited < wait_s:
        time.sleep(poll)
        waited += poll
        mb = available_mb()
        if mb is not None and mb >= min_mb:
            return True, None
    return False, f"memoria disponible sigue por debajo de {min_mb} MB tras esperar {ts['memory_wait_minutes']} min."


# ---------------------------------------------------------------------------
# Construcción del candidato en el worktree propio del runner (solo modo full
# con --ref/--merge — nunca toca el checkout compartido ni los worktrees de tarjeta)
# ---------------------------------------------------------------------------

def ensure_runner_worktree(cfg, repo, base_ref, branches):
    """Crea o reutiliza .dev-wt/.suite/<repo>, lo deja en base_ref + merge de branches.
    Reutilizar la misma ruta entre corridas mantiene la caché de Jest/Vitest tibia
    (node_modules/.cache) — una ruta nueva en cada corrida hace que la primera corrida
    sea mucho más lenta."""
    main_repo = repo_path(cfg, repo)
    wt_root = os.path.join(SERVICES_ROOT, cfg["test_suite"]["worktree_root"])
    os.makedirs(wt_root, exist_ok=True)
    wt = os.path.join(wt_root, repo)

    subprocess.run(["git", "-C", main_repo, "fetch", "origin", "--quiet"], check=True)

    registered = subprocess.run(
        ["git", "-C", main_repo, "worktree", "list", "--porcelain"],
        capture_output=True, text=True,
    ).stdout
    if f"worktree {wt}\n" not in registered and os.path.isdir(wt):
        die(f"{wt} existe pero no está registrado como worktree de {main_repo} — revisión manual.", code=5)

    branch = f"suite/{repo}"
    if f"worktree {wt}\n" in registered:
        # ya existe: solo recolocar en base_ref + merges nuevos
        subprocess.run(["git", "-C", wt, "checkout", "-B", branch, base_ref, "--quiet"], check=True)
    else:
        subprocess.run(
            ["git", "-C", main_repo, "worktree", "add", "--quiet", wt, "-B", branch, base_ref],
            check=True,
        )

    for b in branches or []:
        ref = b if b.startswith("origin/") else f"origin/{b}"
        merged = subprocess.run(
            ["git", "-C", wt, "merge", "--no-ff", "--no-edit", ref],
            capture_output=True, text=True,
        )
        if merged.returncode != 0:
            subprocess.run(["git", "-C", wt, "merge", "--abort"], capture_output=True)
            return wt, {"conflict": True, "branch": b, "detail": merged.stdout + merged.stderr}
    return wt, {"conflict": False}


# ---------------------------------------------------------------------------
# Comandos de prueba por herramienta (Jest: back — Vitest: front)
# ---------------------------------------------------------------------------

def jest_cmd(mode, base_ref, only, out_json):
    cmd = ["npx", "jest", "--json", f"--outputFile={out_json}"]
    if mode == "targeted":
        cmd += [f"--changedSince={base_ref}", "--passWithNoTests"]
    elif only:
        cmd += only  # rutas de archivo de test específicas (re-corrida de fallidos)
    return cmd


def vitest_cmd(mode, base_ref, only, out_json):
    cmd = ["npx", "vitest", "run", "--reporter=json", f"--outputFile={out_json}"]
    if mode == "targeted":
        cmd += [f"--changed={base_ref}"]
    elif only:
        cmd += only
    return cmd


def build_command(repo, mode, base_ref, only, out_json):
    tool = RUNNER_BY_REPO[repo]
    if tool == "jest":
        return jest_cmd(mode, base_ref, only, out_json)
    return vitest_cmd(mode, base_ref, only, out_json)


def parse_jest_json(path):
    with open(path) as f:
        data = json.load(f)
    failures = []
    for suite in data.get("testResults", []):
        for t in suite.get("testResults", []):
            if t.get("status") == "failed":
                failures.append({
                    "file": suite.get("name"),
                    "test": t.get("fullName") or t.get("title"),
                    "message": "\n".join(t.get("failureMessages", []))[:4000],
                })
    return {
        "num_total_tests": data.get("numTotalTests", 0),
        "num_failed_tests": data.get("numFailedTests", 0),
        "num_passed_tests": data.get("numPassedTests", 0),
        "failures": failures,
    }


def parse_vitest_json(path):
    with open(path) as f:
        data = json.load(f)
    failures = []
    for suite in data.get("testResults", data.get("results", [])):
        for t in suite.get("assertionResults", suite.get("testResults", [])):
            if t.get("status") == "failed":
                failures.append({
                    "file": suite.get("name"),
                    "test": t.get("fullName") or t.get("title"),
                    "message": "\n".join(t.get("failureMessages", []))[:4000],
                })
    return {
        "num_total_tests": data.get("numTotalTests", len(failures)),
        "num_failed_tests": data.get("numFailedTests", len(failures)),
        "num_passed_tests": data.get("numPassedTests", 0),
        "failures": failures,
    }
    # NOTA: el shape exacto del reporter --reporter=json de Vitest puede variar entre
    # versiones — confirmar contra la versión real de este repo la primera vez que se
    # use en serio; si el parseo falla, el resultado trae raw_stdout/raw_stderr igual
    # para no perder la evidencia.


def _as_text(v):
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return v or ""


def run_suite(cfg, repo, cwd, mode, base_ref, only, out_json):
    ts = cfg["test_suite"]
    timeout_s = ts["timeout_minutes"].get(repo, 20) * 60
    cmd = build_command(repo, mode, base_ref, only, out_json)
    log(f"{repo}: {' '.join(shlex.quote(c) for c in cmd)}  (cwd={cwd}, timeout={timeout_s}s)")
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        return {
            "status": "timeout",
            "repo": repo, "mode": mode,
            # Con timeout, TimeoutExpired trae bytes aunque se pidiera text=True.
            "raw_stdout": _as_text(e.stdout)[-4000:], "raw_stderr": _as_text(e.stderr)[-4000:],
        }

    parsed = {}
    if os.path.exists(out_json):
        try:
            parser = parse_jest_json if RUNNER_BY_REPO[repo] == "jest" else parse_vitest_json
            parsed = parser(out_json)
        except Exception as e:
            parsed = {"parse_error": str(e)}

    status = "pass" if proc.returncode == 0 else "fail"
    return {
        "status": status,
        "repo": repo, "mode": mode,
        "exit_code": proc.returncode,
        "raw_stdout": proc.stdout[-4000:], "raw_stderr": proc.stderr[-4000:],
        **parsed,
    }


# ---------------------------------------------------------------------------
# Subcomandos
# ---------------------------------------------------------------------------

def cmd_run(cfg, args):
    repo = args.repo
    out_json = args.out or os.path.join(
        SERVICES_ROOT, ".dev-wt", ".suite", f"result-{repo}-{int(time.time())}.json"
    )
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    tmp_jest_json = out_json + ".raw"

    ok, reason = check_health(cfg, wait=True)
    if not ok:
        result = {"status": "env_error", "repo": repo, "mode": args.mode, "reason": reason}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        sys.exit(2)

    with GlobalLock(cfg):
        if args.worktree:
            cwd = args.worktree
            if not os.path.isdir(cwd):
                die(f"--worktree {cwd} no existe.")
        else:
            if not args.ref:
                die("modo sin --worktree requiere --ref (y opcionalmente --merge).")
            cwd, info = ensure_runner_worktree(cfg, repo, args.ref, args.merge)
            if info.get("conflict"):
                result = {
                    "status": "merge_conflict", "repo": repo,
                    "branch": info["branch"], "detail": info["detail"][-4000:],
                }
                print(json.dumps(result, indent=2, ensure_ascii=False))
                sys.exit(4)

        only = None
        if args.only:
            only = load_only(args.only)

        base_ref = args.base or "origin/main"
        result = run_suite(cfg, repo, cwd, args.mode, base_ref, only, tmp_jest_json)

    print(json.dumps(result, indent=2, ensure_ascii=False))
    with open(out_json, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    log(f"resultado guardado en {out_json}")
    sys.exit(0 if result["status"] in ("pass",) else (3 if result["status"] == "timeout" else 1))


def load_only(only_arg):
    """--only acepta: una lista de rutas de archivo de test en la línea de comandos, o
    @<ruta.json> apuntando a un resultado previo de run (reusa sus `failures[].file`,
    deduplicadas)."""
    if len(only_arg) == 1 and only_arg[0].startswith("@"):
        path = only_arg[0][1:]
        with open(path) as f:
            data = json.load(f)
        files = sorted({fa["file"] for fa in data.get("failures", []) if fa.get("file")})
        return files
    return only_arg


def cmd_attribute(cfg, args):
    with open(args.failures) as f:
        data = json.load(f)
    failures = data.get("failures", [])
    if not failures:
        print(json.dumps({"verdicts": []}, indent=2, ensure_ascii=False))
        return

    repo = args.repo
    files = sorted({fa["file"] for fa in failures if fa.get("file")})
    verdicts = []

    ok, reason = check_health(cfg, wait=True)
    if not ok:
        die(f"entorno no saludable para clasificar: {reason}", code=2)

    with GlobalLock(cfg):
        # 1) re-correr en main (base_ref) solo
        wt_main, info = ensure_runner_worktree(cfg, repo, args.base_ref, [])
        out_main = args.failures + ".attr-main.json"
        res_main = run_suite(cfg, repo, wt_main, "full", args.base_ref, files, out_main)
        fails_main = {fa["test"] for fa in res_main.get("failures", [])}

        # 2) si se dan --branches, re-correr con cada una sola (para distinguir
        #    "la rompe esa rama sola" de "solo falla en combinación")
        fails_by_branch = {}
        for b in args.branches or []:
            wt_b, info_b = ensure_runner_worktree(cfg, repo, args.base_ref, [b])
            if info_b.get("conflict"):
                fails_by_branch[b] = None  # conflicto de merge, no de test
                continue
            out_b = args.failures + f".attr-{b.replace('/', '_')}.json"
            res_b = run_suite(cfg, repo, wt_b, "full", args.base_ref, files, out_b)
            fails_by_branch[b] = {fa["test"] for fa in res_b.get("failures", [])}

    for fa in failures:
        test = fa.get("test")
        if test in fails_main:
            verdict = "preexistente_main"
        elif args.branches and any(fails_by_branch.get(b) and test in fails_by_branch[b] for b in args.branches):
            culprits = [b for b in args.branches if fails_by_branch.get(b) and test in fails_by_branch[b]]
            verdict = f"rama:{culprits[0]}" if len(culprits) == 1 else "combinacion"
        elif args.branches:
            verdict = "combinacion"  # solo falla con todas juntas, ninguna por separado
        else:
            verdict = "intermitente"  # no se reprodujo en main sin más contexto para aislar
        verdicts.append({**fa, "verdict": verdict})

    print(json.dumps({"verdicts": verdicts}, indent=2, ensure_ascii=False))


def cmd_check_health(cfg, args):
    ok, reason = check_health(cfg, wait=False)
    print(json.dumps({"ok": ok, "reason": reason}, indent=2, ensure_ascii=False))
    sys.exit(0 if ok else 2)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("run", help="corre pruebas (targeted o full) de un repo")
    pr.add_argument("repo", choices=sorted(RUNNER_BY_REPO))
    pr.add_argument("--worktree", help="ruta de un worktree ya existente (per-tarjeta, targeted)")
    pr.add_argument("--ref", help="base para construir un candidato en el worktree propio del runner (modo full)")
    pr.add_argument("--merge", nargs="*", default=[], help="ramas a mergear sobre --ref (modo full)")
    pr.add_argument("--mode", choices=["targeted", "full"], required=True)
    pr.add_argument("--base", help="ref contra el que medir 'cambiado' en modo targeted (default origin/main)")
    pr.add_argument("--only", nargs="*", help="rutas de test específicas, o @<json de un run previo>")
    pr.add_argument("--out", help="ruta del JSON de resultado (default .dev-wt/.suite/result-*.json)")
    pr.add_argument("--detach", action="store_true",
                    help="lanza la corrida en segundo plano y devuelve enseguida un id; se espera con `wait <id>` "
                         "(el comando de Bash de una sesión muere a los 600 s)")
    pw = sub.add_parser("wait", help="espera (máx. 540 s por llamada) una corrida lanzada con `run --detach`")
    pw.add_argument("id")
    pw.add_argument("--seconds", type=int, default=540)

    pa = sub.add_parser("attribute", help="clasifica fallos re-corriéndolos contra otras bases")
    pa.add_argument("repo", choices=sorted(RUNNER_BY_REPO))
    pa.add_argument("--failures", required=True, help="JSON de un run previo (su campo failures[])")
    pa.add_argument("--base-ref", required=True)
    pa.add_argument("--branches", nargs="*", default=[])

    sub.add_parser("check-health", help="solo diagnóstico de entorno (sin candado ni pruebas)")

    args = p.parse_args()
    cfg = load_config()

    if args.cmd == "wait":
        d = os.path.join(SERVICES_ROOT, ".dev-wt", ".suite")
        log_p, exit_p = os.path.join(d, f"detached-{args.id}.log"), os.path.join(d, f"detached-{args.id}.exit")
        if not os.path.exists(log_p):
            die(f"no existe la corrida {args.id}", code=2)
        end = time.time() + min(args.seconds, 540)
        while not os.path.exists(exit_p) and time.time() < end:
            time.sleep(5)
        with open(log_p, errors="ignore") as f:
            print("".join(f.readlines()[-60:]), end="")
        if os.path.exists(exit_p):
            code = int(open(exit_p).read().strip() or 4)
            print(f"EXIT={code}")
            sys.exit(code)
        print(f"STILL_RUNNING id={args.id} — vuelve a llamar con: suite_runner.py wait {args.id}")
        sys.exit(75)
    if args.cmd == "run" and args.detach:
        d = os.path.join(SERVICES_ROOT, ".dev-wt", ".suite")
        os.makedirs(d, exist_ok=True)
        rid = f"{time.strftime('%H%M%S')}-{os.getpid()}"
        log_p, exit_p = os.path.join(d, f"detached-{rid}.log"), os.path.join(d, f"detached-{rid}.exit")
        argv = [a for a in sys.argv[1:] if a != "--detach"]
        subprocess.Popen(["setsid", "nohup", "bash", "-c", '"$0" "$@"; echo $? > "$EXITF"', sys.executable, os.path.abspath(__file__), *argv],
                         stdout=open(log_p, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         env={**os.environ, "EXITF": exit_p}, start_new_session=True)
        print(f"DETACHED id={rid} log={log_p}")
        print(f"Espera con: suite_runner.py wait {rid}   (repite la llamada mientras diga STILL_RUNNING)")
        sys.exit(0)
    if args.cmd == "run":
        cmd_run(cfg, args)
    elif args.cmd == "attribute":
        cmd_attribute(cfg, args)
    elif args.cmd == "check-health":
        cmd_check_health(cfg, args)


if __name__ == "__main__":
    main()
