#!/usr/bin/env python3
"""Ejecuta una cola de tarjetas del Kanban, una sesión limpia de Claude Code por tarjeta.

Uso:  python3 tasks/_scripts/run_queue.py --queue tasks/_queues/COB.json [--only COB-01 ...] [--dry-run]
      [--validate] [--assume-external-done] [--max-parallel N] [--accounts cuentas.json] [--pause-at 0.9]
Detalle y formato de la cola: docs/ejecucion-por-cola.md. Solo stdlib.
"""
import argparse
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_model  # noqa: E402  (fuente única del modelo: config.local.json → agent_model)
import queue_accounts as accts  # noqa: E402  (varias cuentas de Claude: elección, agotadas, validación)
import queue_guard as guard  # noqa: E402  (vigilancia de sesiones: avance real, bucles de pruebas, cuota)
from queue_control import read_control  # noqa: E402  (órdenes pause/resume/cancel de Factory)
from queue_status import build_status, write_status  # noqa: E402  (contrato de estado de la cola)

TB = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))   # task-board/
ROOT = os.path.dirname(TB)                                                  # raíz del workspace
KANBAN = os.path.join(TB, ".claude", "skills", "kanban-orchestrator", "scripts", "kanban_api.py")
REPOS = ("back", "front", "task-board")
FETCHED = {}              # repo -> hora del último `git fetch` (con 35 tarjetas, un fetch por tarjeta era lentísimo)
FETCH_TTL_SECONDS = 30
STALL_SECONDS = 45 * 60
POLL_SECONDS = 20
MAX_ATTEMPTS = 2


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def say(msg):
    print(f"[{now()}] {msg}", flush=True)


def sh(cmd, cwd=None, timeout=300):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def kanban(*args):
    rc, out, err = sh(["python3", KANBAN, *args], cwd=TB)
    if rc != 0:
        raise RuntimeError(f"kanban_api {' '.join(args[:2])}: {err or out}")
    return out


def find_claude(explicit):
    if explicit:
        return explicit
    env = os.environ.get("CLAUDE_BIN")
    if env:
        return env
    found = shutil.which("claude")
    if found:
        return found
    cands = sorted(glob.glob(os.path.expanduser(
        "~/.vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude")))
    if cands:
        return cands[-1]
    sys.exit("No encuentro el binario de claude: pasa --claude-bin o define CLAUDE_BIN.")


def child_env(config_dir, token_env=None):
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("CLAUDE_CODE_") or k in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT",
                                                          "CLAUDE_AGENT_SDK_VERSION", "CLAUDE_CONFIG_DIR"))}
    if config_dir:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    if token_env and os.environ.get(token_env):      # el token solo viaja en el entorno del hijo, nunca a disco ni a mensajes
        env["CLAUDE_CODE_OAUTH_TOKEN"] = os.environ[token_env]
    # Sin esto, en modo -p los agentes y comandos largos pasan a segundo plano, la sesión principal termina su turno
    # "esperando avisos" y el proceso sale a los 10 min dejando el trabajo a medias. Con esto, cada Agent espera.
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    # Con lo de arriba no hay segundo plano, y el tope por omisión de un comando Bash es de 2 min: una prueba larga
    # moría sin resultado y el vigilante lo leía como "bucle de pruebas".
    env["BASH_DEFAULT_TIMEOUT_MS"] = "600000"
    env["BASH_MAX_TIMEOUT_MS"] = "600000"
    return env


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def merge_includes(q, base_dir, seen=()):
    """Una cola puede traer `"include": ["MUR.json", ...]` (rutas relativas a su carpeta): junta las tarjetas de
    esas colas en una sola para que un único planificador garantice que dos sesiones nunca compartan repo.
    Cada tarjeta conserva el `context_note` de su cola de origen; el orden es el `order` de la cola que incluye
    (o, si no lo trae, el de cada cola incluida una tras otra). Las `external` se unen."""
    if not q.get("include"):
        return q
    cards, order, external = list(q.get("cards", [])), [], dict(q.get("external", {}))
    for f in q["include"]:
        p = f if os.path.isabs(f) else os.path.join(base_dir, f)
        if p in seen:
            sys.exit(f"Cola incluida en círculo: {p}")
        sub = load_json(p)
        if not sub:
            sys.exit(f"No pude leer la cola incluida {p}")
        sub = merge_includes(sub, os.path.dirname(p), seen + (p,))
        for c in sub["cards"]:
            c = dict(c)
            c.setdefault("context_note", sub.get("context_note", ""))
            cards.append(c)
        order += [n for n in sub.get("order", []) if n not in order]
        external.update(sub.get("external", {}))
    q = dict(q)
    q["cards"] = cards
    q["order"] = list(q.get("order") or order)
    q["external"] = external
    return q


def validate(q, max_repos):
    """Revisa la cola antes de lanzar nada. Devuelve la lista de errores (vacía = bien)."""
    errs, nums = [], [c.get("number") for c in q["cards"]]
    cards = {c["number"]: c for c in q["cards"] if c.get("number")}
    for n in nums:
        if nums.count(n) > 1:
            errs.append(f"{n}: tarjeta repetida")
    ext = q.get("external", {})
    for c in q["cards"]:
        n = c.get("number", "?")
        if not isinstance(c.get("id"), int) or c["id"] <= 0:
            errs.append(f"{n}: falta `id` numérico del Kanban")
        repos = c.get("repos") or []
        if not repos or any(r not in REPOS for r in repos):
            errs.append(f"{n}: `repos` debe ser una lista no vacía de {REPOS}")
        elif len(repos) > max_repos:
            errs.append(f"{n}: toca {len(repos)} repos (máximo {max_repos}, size_gate)")
        for d in c.get("depends", []):
            if d == n:
                errs.append(f"{n}: depende de sí misma")
            elif d not in cards and d not in ext:
                errs.append(f"{n}: depende de {d}, que no está en la cola ni en `external` (con su id)")
    for n, i in ext.items():
        if n in cards:
            continue
        if not isinstance(i, int) or i <= 0:
            errs.append(f"external {n}: id inválido")
    for n in q.get("order", []):
        if n not in cards:
            errs.append(f"`order` menciona {n}, que no está en `cards`")
    # ciclos (solo entre tarjetas de la cola)
    state = {}

    def visit(n, path):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            errs.append("ciclo de dependencias: " + " → ".join(path + [n]))
            return
        state[n] = 1
        for d in cards[n].get("depends", []):
            if d in cards:
                visit(d, path + [n])
        state[n] = 2
    for n in cards:
        visit(n, [])
    return errs


EXTERNAL_RECHECK_SECONDS = 300


def card_keys(state):
    """Claves de tarjeta de `.state.json`: ignora las reservadas (`_control_seq`, ...), que empiezan por `_`."""
    return [k for k in state if not str(k).startswith("_")]


def compute_run_state(paused, n_running, launched, cancelled):
    """Estado visible de la cola. `paused` es la orden vigente; solo se ve `paused` cuando no quedan sesiones."""
    if cancelled:
        return "cancelled"
    if paused:
        return "running" if n_running else "paused"
    return "running" if (n_running or launched) else "queued"


def final_run_state(statuses, cancelled, last):
    """Estado al terminar: cancelled | done (todas done) | failed (alguna failed/blocked) | el último de marcha."""
    if cancelled:
        return "cancelled"
    statuses = list(statuses)
    if statuses and all(x == "done" for x in statuses):
        return "done"
    if any(x in ("failed", "blocked") for x in statuses):
        return "failed"
    return last


def apply_order(paused, orden):
    """Aplica una orden de control. Devuelve (paused, cancel). Sin `command` (solo `account_order`) no cambia nada."""
    cmd = (orden or {}).get("command")
    if cmd == "pause":
        return True, False
    if cmd == "resume":
        return False, False
    return paused, cmd == "cancel"


def cancel_card(s, seconds):
    """Una sesión cancelada por orden vuelve a pendiente sin gastar el intento."""
    s["status"], s["note"] = "pending", "cancelada por orden"
    s["attempts"] = max(0, s["attempts"] - 1)
    s["seconds"] = s.get("seconds", 0) + int(seconds)


class Queue:
    quota_pause = 0                                  # segundos de pausa pedidos por una sesión que chocó con la cuota
    run_state = "queued"                             # estado visible de la cola (contrato de estado)
    paused = False                                   # orden de pausa vigente
    cancelled = False
    launched = False                                 # ya se lanzó al menos una sesión
    accounts = None                                  # cuentas de `--accounts` (None = comportamiento de siempre)
    pause_at = accts.DEFAULT_PAUSE_AT
    account_order = None                             # claves en el orden pedido por una orden de control
    last_usage = None                                # uso de la cuenta de la última sesión con dato

    def __init__(self, path, only):
        self.path = path
        self.q = load_json(path)
        if not self.q:
            sys.exit(f"No pude leer la cola {path}")
        self.q = merge_includes(self.q, os.path.dirname(os.path.abspath(path)), (os.path.abspath(path),))
        self.name = self.q["name"]
        cfg = load_json(os.path.join(TB, "config.local.json"), {})
        errs = validate(self.q, int(cfg.get("sprint_budget", {}).get("size_gate", {}).get("max_repos_touched", 2)))
        if errs:
            sys.exit("Cola inválida:\n  - " + "\n  - ".join(errs))
        self.cards = {c["number"]: c for c in self.q["cards"]}
        self.external = {k: v for k, v in self.q.get("external", {}).items() if k not in self.cards}
        self.ext_cache = {}                     # n -> (hora de la revisión, ¿fusionada?)
        self.assume_external = False            # --assume-external-done (solo dry-run)
        self.order = [n for n in self.q.get("order", []) if n in self.cards] + \
                     [n for n in self.cards if n not in self.q.get("order", [])]
        self.max_parallel = int(self.q.get("max_parallel", 2))
        self.only = set(only) if only else None
        if self.only:
            for n in self.only:
                if n not in self.cards:
                    sys.exit(f"{n} no está en la cola")
        self.ia_tag = cfg["tags"]["ia"]
        self.user_id = cfg["developer"]["user_id"]
        self.ceiling = float(cfg.get("sprint_budget", {}).get("session_ceiling_hours", 3.5)) * 3600
        self.state_path = os.path.join(TB, "tasks", "_queues", f"{self.name}.state.json")
        self.status_path = os.path.join(TB, "tasks", "_queues", f"{self.name}.status.json")
        self.control_path = os.path.join(TB, "tasks", "_queues", f"{self.name}.control.json")
        self.state = load_json(self.state_path, {})
        self.exhausted = {}
        self.account_order = self.state.get("_account_order")
        self.log_dir = os.path.join(TB, "tasks", "_logs", self.name)
        os.makedirs(self.log_dir, exist_ok=True)
        with open(os.path.join(TB, "tasks", "_queues", "PROMPT_TARJETA.md")) as f:
            self.template = f.read()

    # ---- estado ----
    def st(self, n):
        return self.state.setdefault(n, {"status": "pending", "attempts": 0})

    def save(self):
        save_json(self.state_path, self.state)
        self.write_traspaso()

    def refresh_run_state(self, n_running):
        self.run_state = compute_run_state(self.paused, n_running, self.launched, self.cancelled)
        return self.run_state

    def write_status(self, run_state=None):
        """Escribe `<cola>.status.json` (contrato de estado); `run_state` puede ser un dict con `reason`."""
        cards = [{"key": n, "id": self.cards[n]["id"], "title": self.cards[n].get("title") or n,
                  "after": self.cards[n]["depends"], "repos": self.cards[n]["repos"],
                  "account": self.state.get(n, {}).get("account")}
                 for n in self.order if self.selected(n)]
        state = {k: self.state[k] for k in card_keys(self.state)}
        return write_status(self.status_path, build_status(
            self.name, cards, state, run_state or self.run_state, os.getpid(), self.last_usage, datetime.now()))

    def usage_by_account(self):
        """Uso de cada cuenta (archivos de cuota por cuenta) con las marcadas agotadas en esta corrida por encima."""
        usage = {a["key"]: guard.read_usage(a["key"]) for a in self.accounts}
        for key, u in self.exhausted.items():
            if u.get("resets_at", 0) > time.time():
                usage[key] = u
        return usage

    def pick_account(self):
        return accts.pick_account(self.accounts, self.usage_by_account(), self.pause_at, time.time(),
                                  self.account_order, os.environ)

    def account_wait(self):
        return accts.wait_seconds(self.accounts, self.usage_by_account(), time.time(), self.account_order, os.environ)

    def nothing_left(self):
        """True si ninguna tarjeta seleccionada queda por lanzar (pendiente con intentos disponibles)."""
        return not any(self.st(n)["status"] == "pending" and self.st(n)["attempts"] < MAX_ATTEMPTS
                       for n in self.order if self.selected(n))

    def write_traspaso(self):
        lines = [f"# Traspaso — cola {self.name}", "",
                 "Generado por `tasks/_scripts/run_queue.py` (no editar a mano; se reescribe en cada cambio). "
                 "Cómo funciona: `docs/ejecucion-por-cola.md`. Logs: `tasks/_logs/%s/`." % self.name, "",
                 f"Actualizado: {now()}", "",
                 "| Tarjeta | Repos | Estado | Intentos | Duración | Costo sesión principal (USD) | Nota |",
                 "|---|---|---|---|---|---|---|"]
        for n in self.order:
            c, s = self.cards[n], self.st(n)
            dur = f"{int(s.get('seconds', 0) // 60)} min" if s.get("seconds") else "—"
            cost = f"{s['cost_usd']:.2f}" if s.get("cost_usd") is not None else "—"
            note = (s.get("note") or "").replace("\n", " ").replace("|", "/")[:220]
            lines.append(f"| {n} (id {c['id']}) | {', '.join(c['repos'])} | {s['status']} | {s['attempts']} | {dur} | {cost} | {note} |")
        with open(os.path.join(TB, f"TRASPASO_{self.name}.md"), "w") as f:
            f.write("\n".join(lines) + "\n")

    # ---- git ----
    def branch_state(self, n):
        """Ramas de la tarjeta fusionadas / sin fusionar a origin/main, por repo.
        Cuenta ramas remotas y locales (la sesión puede fusionar sin publicar la rama)
        y, si la rama ya se borró, el commit de fusión `Merge feature/<n>-<id>-...` en main."""
        base = f"feature/{n}-{self.card_id(n)}-"
        merged, unmerged = [], []
        for repo in REPOS:
            d = os.path.join(ROOT, repo)
            if not os.path.isdir(os.path.join(d, ".git")) and not os.path.isfile(os.path.join(d, ".git")):
                continue
            if time.time() - FETCHED.get(d, 0) > FETCH_TTL_SECONDS:
                sh(["git", "fetch", "-q", "origin"], cwd=d, timeout=180)
                FETCHED[d] = time.time()
            found_merged = False
            for flag, pat in (("-r", f"origin/{base}*"), ("", f"{base}*")):
                for kind, lst in (("--merged", merged), ("--no-merged", unmerged)):
                    cmd = ["git", "branch"] + ([flag] if flag else []) + [kind, "origin/main", "--list", pat]
                    _, out, _ = sh(cmd, cwd=d)
                    names = [x.strip().lstrip("*+ ").strip() for x in out.splitlines() if x.strip()]
                    for x in names:
                        tag = f"{repo}:{x}"
                        if tag not in lst:
                            lst.append(tag)
                        if kind == "--merged":
                            found_merged = True
            if not found_merged:
                _, out, _ = sh(["git", "log", "origin/main", "--merges", "--oneline", f"--grep=Merge {base}"], cwd=d)
                if out.strip():
                    merged.append(f"{repo}:main(merge commit)")
        # una rama que figura como fusionada (remota o local) no cuenta como pendiente
        merged_names = {m.split(":", 1)[1].replace("origin/", "") for m in merged}
        unmerged = [u for u in unmerged if u.split(":", 1)[1].replace("origin/", "") not in merged_names]
        return merged, unmerged

    def is_merged(self, n):
        merged, unmerged = self.branch_state(n)
        return bool(merged) and not unmerged

    # ---- planificación ----
    def selected(self, n):
        return self.only is None or n in self.only

    def card_id(self, n):
        return self.cards[n]["id"] if n in self.cards else self.external[n]

    def external_done(self, n):
        """Dependencia de otra cola/serie (`external`): cuenta como hecha si su rama ya está fusionada a main.
        Se verifica con git (no por la columna del Kanban) y se cachea 5 min para no hacer fetch en cada vuelta."""
        if self.assume_external:
            return True
        hit = self.ext_cache.get(n)
        if hit and (hit[1] or time.time() - hit[0] < EXTERNAL_RECHECK_SECONDS):
            return hit[1]
        ok = self.is_merged(n)
        self.ext_cache[n] = (time.time(), ok)
        return ok

    def dep_done(self, d):
        return self.st(d)["status"] == "done" if d in self.cards else self.external_done(d)

    def deps_ok(self, n):
        for d in self.cards[n]["depends"]:
            if self.only is not None and d in self.cards and d not in self.only:
                continue
            if not self.dep_done(d):
                return False
        return True

    def deps_dead(self, n):
        for d in self.cards[n]["depends"]:
            if d not in self.cards or (self.only is not None and d not in self.only):
                continue
            if self.st(d)["status"] in ("failed", "blocked"):
                return True
        return False

    def waiting_external(self, n):
        return [d for d in self.cards[n]["depends"] if d not in self.cards and not self.external_done(d)]

    def pick(self, running):
        used = set()
        for r in running:
            used |= set(self.cards[r]["repos"])
        if len(running) >= self.max_parallel:
            return None
        for n in self.order:
            if not self.selected(n) or n in running:
                continue
            s = self.st(n)
            if s["status"] != "pending" or s["attempts"] >= MAX_ATTEMPTS:
                continue
            if not self.deps_ok(n):
                continue
            if used & set(self.cards[n]["repos"]):
                continue
            return n
        return None


def ensure_infra():
    rc, out, _ = sh(["docker", "ps", "--format", "{{.Names}}"])
    if rc != 0:
        raise RuntimeError("Docker no responde")
    if "postgres" not in out:
        say("Postgres apagado: levantándolo")
        rc, o, e = sh(["docker", "compose", "up", "-d", "postgres"], cwd=ROOT, timeout=240)
        if rc != 0:
            raise RuntimeError(f"No pude levantar postgres: {e or o}")
        time.sleep(15)


def launch(queue, n, claude_bin, config_dir, account=None):
    c, s = queue.cards[n], queue.st(n)
    ensure_infra()
    kanban("tag-add", str(c["id"]), str(queue.ia_tag))
    kanban("assign", str(c["id"]), str(queue.user_id))
    title = n
    try:
        d = json.loads(kanban("card", str(c["id"])))
        d = d.get("data", d)
        title = (d.get("title") or n).split(" — ", 1)[-1]
    except Exception:
        pass
    prompt = queue.template.format(
        number=n, title=title, card_id=c["id"], repos=", ".join(c["repos"]),
        depends=", ".join(c["depends"]) or "ninguna",
        context_note=c.get("context_note") or queue.q.get("context_note", ""),
        agent_model=agent_model.get_model())
    if s.get("hint"):                                 # el intento anterior se cortó por un bucle: se le avisa
        prompt += "\n\n" + s["hint"]
    s["attempts"] += 1
    s["status"] = "running"
    s["started"] = now()
    s["account"] = account["key"] if account else None     # una sesión nunca cambia de cuenta
    log_path = os.path.join(queue.log_dir, f"{n}.log")
    logf = open(log_path, "a")
    logf.write(f"\n===== intento {s['attempts']} — {now()} =====\n")
    logf.flush()
    cmd = [claude_bin, "-p", prompt, "--model", agent_model.get_model(), "--dangerously-skip-permissions",
           "--output-format", "stream-json", "--verbose"]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, env=child_env(account["config_dir"] if account else config_dir,
                                          account.get("token_env") if account else None),
                            start_new_session=True)
    queue.save()
    say(f"{n} lanzada (intento {s['attempts']}, pid {proc.pid}) — {title}")
    return {"proc": proc, "log": log_path, "logf": logf, "t0": time.time(),
            "last_size": os.path.getsize(log_path), "last_growth": time.time(), "watch": guard.Watch(log_path, account=s["account"])}


def pause_for_quota(secs, stop, label, tick=None):
    """Pausa hasta el reinicio de la cuota de Claude (sin gastar reintentos de ninguna tarjeta)."""
    say(f"Cuota de Claude agotada ({label}): pausa de {secs // 60} min hasta el reinicio de la ventana.")
    end = time.time() + secs
    while time.time() < end and not stop["flag"]:
        if tick:
            tick()                                      # latido del status durante la espera
        time.sleep(min(30, max(1, end - time.time())))


def kill(run):
    try:
        os.killpg(os.getpgid(run["proc"].pid), signal.SIGTERM)
        time.sleep(5)
        os.killpg(os.getpgid(run["proc"].pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def read_result(log_path):
    res = None
    try:
        with open(log_path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400000))
            for line in f.read().decode("utf-8", "ignore").splitlines():
                if line.startswith('{"type":"result"') or ('"type":"result"' in line and line.startswith("{")):
                    try:
                        res = json.loads(line)
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return res


def finish(queue, n, run, reason):
    s = queue.st(n)
    FETCHED.clear()          # la sesión acaba de fusionar: nunca usar un fetch viejo para decidir si terminó
    s["seconds"] = s.get("seconds", 0) + int(time.time() - run["t0"])
    res = read_result(run["log"])
    text = (res or {}).get("result") or ""
    if res:
        s["cost_usd"] = (s.get("cost_usd") or 0) + float(res.get("total_cost_usd") or 0)
    # solo cuenta la última línea: el texto puede citar «RESULTADO: BLOQUEADA» (p. ej. al documentar el contrato) sin estar bloqueada
    final_line = text.strip().splitlines()[-1] if text.strip() else ""
    blocked_text = final_line.startswith("RESULTADO: BLOQUEADA")
    ok_text = final_line.startswith("RESULTADO: OK")
    if reason == "cuota agotada" and queue.accounts and s.get("account"):
        # con cuentas solo se agota la de esta sesión: la tarjeta vuelve a pendiente y las demás siguen en la suya
        until = accts.mark_exhausted(queue.exhausted, s["account"], run["watch"].quota_until, time.time())
        s["status"], s["note"] = "pending", f"cuenta {s['account']} agotada; se reintenta con otra"
        s["attempts"] = max(0, s["attempts"] - 1)
        say(f"{n} cortada por cuota de la cuenta {s['account']} (hasta {datetime.fromtimestamp(until):%H:%M}); "
            f"se reintentará con otra cuenta")
        queue.save()
        return
    if reason == "cuota agotada":                     # no es culpa de la tarjeta: no gasta el intento
        s["status"], s["note"] = "pending", "pausada: cuota de Claude agotada"
        s["attempts"] = max(0, s["attempts"] - 1)
        queue.quota_pause = max(getattr(queue, "quota_pause", 0), run["watch"].quota_wait())
        say(f"{n} cortada por cuota de Claude; se reanudará al reiniciarse")
        queue.save()
        return
    if reason in ("bucle de pruebas", "atascada sin avance real"):
        s["hint"] = guard.hint_for(reason)
    merged = queue.is_merged(n)
    last = text.strip().splitlines()[-1] if text.strip() else ""
    if merged and not blocked_text:
        s.pop("hint", None)
        s["status"] = "done"
        s["note"] = last or "fusionada a main"
        say(f"{n} OK — fusionada a main ({reason})")
    else:
        why = reason if reason != "exit" else ("sin fusión verificada en main" if ok_text else (last or "terminó sin resultado"))
        s["note"] = f"{last or why}"[:300]
        if s["attempts"] >= MAX_ATTEMPTS or blocked_text:
            s["status"] = "failed"
            say(f"{n} FALLÓ definitivamente: {s['note']}")
        else:
            s["status"] = "pending"
            say(f"{n} no cerró ({why}); se reintentará")
    queue.save()


def simulate(queue):
    """Dry-run: muestra las oleadas con duraciones iguales para ver el orden."""
    done, running, wave = set(), [], 0
    for n in queue.order:
        queue.st(n)["status"] = "pending"
        queue.st(n)["attempts"] = 0      # el estado real (intentos gastados) no debe falsear la simulación
    while True:
        started = []
        while True:
            n = queue.pick(running)
            if not n:
                break
            queue.st(n)["status"] = "running"
            running.append(n)
            started.append(n)
        if not running:
            break
        wave += 1
        print(f"Oleada {wave}: " + "  ‖  ".join(f"{n} ({', '.join(queue.cards[n]['repos'])})" for n in running))
        for n in running:
            queue.st(n)["status"] = "done"
        running = []
    left = [n for n in queue.order if queue.selected(n) and queue.st(n)["status"] == "pending"]
    if left:
        print("Sin poder lanzar:", ", ".join(left))
        report_waiting(queue, left)


def report_waiting(queue, left):
    """Dice qué tarjetas esperan una dependencia de otra serie que todavía no está fusionada a main."""
    for n in left:
        w = queue.waiting_external(n)
        if w:
            say(f"{n} espera dependencias externas no fusionadas a main: {', '.join(w)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--claude-bin")
    ap.add_argument("--config-dir", help="CLAUDE_CONFIG_DIR de las sesiones (por defecto, el del usuario: ~/.claude)")
    ap.add_argument("--accounts", help="archivo JSON con la lista de cuentas de Claude [{key, config_dir, token_env, "
                                       "active, position}]: se elige una por tarjeta (sustituye a --config-dir)")
    ap.add_argument("--pause-at", type=float, default=accts.DEFAULT_PAUSE_AT,
                    help="uso de la ventana de 5 h (0-1) desde el que una cuenta deja de recibir tarjetas (por omisión 0.9)")
    ap.add_argument("--max-parallel", type=int)
    ap.add_argument("--assume-external-done", action="store_true",
                    help="da por fusionadas las dependencias `external` (para ver el plan completo en --dry-run)")
    ap.add_argument("--validate", action="store_true", help="solo valida el JSON de la cola y sale")
    args = ap.parse_args()

    queue = Queue(os.path.join(TB, args.queue) if not os.path.isabs(args.queue) else args.queue, args.only)
    if args.max_parallel:
        queue.max_parallel = args.max_parallel
    queue.assume_external = args.assume_external_done
    queue.pause_at = args.pause_at
    if args.accounts:
        if args.config_dir:
            sys.exit("Usa --accounts o --config-dir, no los dos.")
        if not 0 < args.pause_at <= 1:
            sys.exit("--pause-at debe estar entre 0 y 1.")
        queue.accounts, errs = accts.load_accounts(args.accounts)
        if errs:
            sys.exit("Archivo de cuentas inválido:\n  - " + "\n  - ".join(errs))
        for var in accts.missing_token_vars(queue.accounts, os.environ):
            say(f"AVISO: la variable de entorno {var} no está definida: su cuenta no se usará.")
        if not any(a["active"] and accts.has_token(a, os.environ) for a in queue.accounts):
            sys.exit("Ninguna cuenta activa y con su token disponible.")
    if args.validate:
        say(f"Cola {queue.name} válida: {len(queue.cards)} tarjetas, {len(queue.external)} dependencias externas"
            + (f", {len(queue.accounts)} cuentas." if queue.accounts else "."))
        return
    if args.dry_run:
        simulate(queue)
        return
    for changed in agent_model.sync(agent_model.get_model()):   # frontmatter de los agentes al día con la config
        say(f"agente alineado con agent_model: {os.path.relpath(changed, TB)}")
    claude_bin = find_claude(args.claude_bin)
    say(f"Cola {queue.name}: {len([n for n in queue.order if queue.selected(n)])} tarjetas, "
        f"{queue.max_parallel} sesiones a la vez. Binario: {claude_bin}")

    # Reanudar: lo que ya está fusionado en main cuenta como hecho; lo que quedó 'running' vuelve a pendiente.
    for n in queue.order:
        if not queue.selected(n):
            continue
        s = queue.st(n)
        if s["status"] in ("running", "failed", "blocked"):
            s["status"] = "pending"
            if s["status"] == "pending" and s["attempts"] >= MAX_ATTEMPTS:
                s["attempts"] = MAX_ATTEMPTS - 1
        if s["status"] != "done" and queue.is_merged(n):
            s["status"] = "done"
            s["note"] = "ya estaba fusionada a main"
    queue.save()
    queue.write_status()                                  # estado inicial: queued

    running = {}
    stop = {"flag": False}

    def on_signal(signum, frame):
        stop["flag"] = True
        say("Señal recibida: terminando sesiones y guardando estado…")
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    try:
        quota_tick = lambda: queue.write_status({"state": "paused", "reason": "quota"})  # noqa: E731
        while not stop["flag"]:
            orden = read_control(queue.control_path, queue.state.get("_control_seq"))
            if orden:
                queue.paused, cancel = apply_order(queue.paused, orden)
                queue.state["_control_seq"] = orden["seq"]
                if orden.get("account_order") and queue.accounts:      # reordena las cuentas a partir de ahora
                    queue.account_order = [str(k) for k in orden["account_order"]]
                    queue.state["_account_order"] = queue.account_order
                    say(f"Orden de cuentas: {', '.join(queue.account_order)}")
                if orden.get("command"):
                    say(f"Orden de control #{orden['seq']}: {orden['command']}")
                if cancel:
                    queue.cancelled = True
                    for n, r in list(running.items()):
                        kill(r)
                        r["logf"].close()
                        cancel_card(queue.st(n), time.time() - r["t0"])
                        del running[n]
                queue.save()
                if queue.cancelled:
                    queue.refresh_run_state(0)
                    break
            if queue.accounts:                         # con cuentas: se espera solo si ninguna está apta
                wait = 0 if queue.pick_account() else queue.account_wait()
            else:
                wait = guard.quota_wait_seconds()      # otra cola (o esta) ya vio la ventana de 5 h casi agotada
            if wait and not running and not (queue.accounts and queue.nothing_left()):
                queue.write_status({"state": "paused", "reason": "quota"})
                pause_for_quota(wait, stop, "cuentas sin cuota" if queue.accounts else "lectura compartida de cuota",
                                quota_tick)
                continue
            while not stop["flag"] and not wait and not queue.paused:
                account = queue.pick_account() if queue.accounts else None
                if queue.accounts and not account:
                    break                               # las sesiones en marcha siguen; no se lanzan más hasta una cuenta apta
                n = queue.pick(list(running))
                if not n:
                    break
                try:
                    running[n] = launch(queue, n, claude_bin, args.config_dir, account)
                    queue.launched = True
                except Exception as e:  # infraestructura caída: no gastar el intento
                    queue.st(n)["status"] = "pending"
                    queue.st(n)["attempts"] = max(0, queue.st(n)["attempts"] - 1)
                    queue.save()
                    say(f"No pude lanzar {n}: {e}. Cola detenida.")
                    stop["flag"] = True
            if not running and (not queue.paused or queue.nothing_left()):
                break                                   # en pausa se sigue leyendo control.json esperando resume/cancel
            queue.write_status(queue.refresh_run_state(len(running)))
            time.sleep(POLL_SECONDS)
            for n in list(running):
                r = running[n]
                code = r["proc"].poll()
                size = os.path.getsize(r["log"])
                if size != r["last_size"]:
                    r["last_size"], r["last_growth"] = size, time.time()
                u = r["watch"].usage()
                if any(v is not None for v in u.values()):
                    queue.last_usage = {"account": r["watch"].account, **u}   # uso de la cuenta de la última sesión con dato
                verdict = r["watch"].verdict()         # cuota agotada | bucle de pruebas | atascada sin avance real
                if verdict == "cuota agotada":         # el CLI imprime el aviso y sale: se mira antes del "exit"
                    if code is None:
                        kill(r)
                    r["logf"].close(); del running[n]
                    finish(queue, n, r, verdict)
                elif code is not None:
                    r["logf"].close()
                    del running[n]
                    finish(queue, n, r, "exit")
                elif verdict:
                    say(f"{n}: {verdict}; terminando y reintentando con aviso")
                    kill(r); r["logf"].close(); del running[n]
                    finish(queue, n, r, verdict)
                elif time.time() - r["t0"] > queue.ceiling:
                    say(f"{n}: pasó el tope de {queue.ceiling / 3600:.1f} h; terminando")
                    kill(r); r["logf"].close(); del running[n]
                    finish(queue, n, r, "tope de tiempo")
                elif time.time() - r["last_growth"] > STALL_SECONDS:
                    say(f"{n}: sin actividad hace {STALL_SECONDS // 60} min; terminando")
                    kill(r); r["logf"].close(); del running[n]
                    finish(queue, n, r, "atascada sin actividad")
            if queue.quota_pause:                       # las demás sesiones comparten la cuota: también se detienen
                for m, rm in list(running.items()):
                    kill(rm)
                    rm["logf"].close()
                    sm = queue.st(m)
                    sm["status"], sm["note"] = "pending", "pausada: cuota de Claude agotada"
                    sm["attempts"] = max(0, sm["attempts"] - 1)
                    sm["seconds"] = sm.get("seconds", 0) + int(time.time() - rm["t0"])
                    del running[m]
                queue.save()
                secs, queue.quota_pause = queue.quota_pause, 0
                queue.write_status({"state": "paused", "reason": "quota"})
                pause_for_quota(secs, stop, "cola", quota_tick)
    finally:
        for n, r in list(running.items()):
            kill(r)
            r["logf"].close()
            queue.st(n)["status"] = "pending"
            queue.st(n)["note"] = "interrumpida por el operador"
        # marcar bloqueadas las que dependen de una fallida
        for n in queue.order:
            if queue.selected(n) and queue.st(n)["status"] == "pending" and queue.deps_dead(n):
                queue.st(n)["status"] = "blocked"
                queue.st(n)["note"] = "depende de una tarjeta fallida"
        queue.save()
        sel = [n for n in queue.order if queue.selected(n)]
        queue.run_state = final_run_state([queue.st(n)["status"] for n in sel], queue.cancelled, queue.run_state)
        queue.write_status()                              # último status, también tras SIGINT/SIGTERM

    sel = [n for n in queue.order if queue.selected(n)]
    report_waiting(queue, [n for n in sel if queue.st(n)["status"] == "pending"])
    say("Resumen: " + ", ".join(f"{n}={queue.st(n)['status']}" for n in sel))


if __name__ == "__main__":
    main()
