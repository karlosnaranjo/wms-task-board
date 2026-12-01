#!/usr/bin/env python3
"""compat.py — ¿la tarjeta que se va a meter en la cola choca con otras tarjetas aún sin liberar? (solo stdlib)

Misma copia en enpiso-task-board, once11/task-board y factory/task-board (el que lo importa pasa sus repos y su raíz).

Origen (2026-11-13): la tarjeta «Total módulos» usaba una función del back que OTRA tarjeta (los colores de «Niveles de alerta», ya en
Pruebas OK pero sin liberar) había eliminado. Git las junta sin error y recién el despliegue lo descubrió, con 33 pruebas rotas. Dos avisos
tempranos, ambos solo lectura (git, sin tocar ningún checkout):

  1. solapes: archivos que el plan/descripción de la tarjeta nombra (o, si la tarjeta ya tiene rama, los que realmente cambió) y que también
     cambió alguna rama remota aún sin fusionar a la base (origin/main).
  2. símbolos retirados: solo si la tarjeta ya tiene rama — funciones/métodos que otra rama sin fusionar eliminó y que la rama de la tarjeta
     usa en las líneas que agregó (justo el caso de arriba).
"""
import os
import re
import subprocess
import time

CODE_GLOBS = ("*.php", "*.js", "*.jsx", "*.ts", "*.tsx", "*.py")
PATH_RX = re.compile(r"[\w./\-]+\.(?:php|jsx?|tsx?|py)\b")
FUNC_RX = re.compile(r"^[-+]\s*(?:(?:public|protected|private|static|final|export|default|async)\s+)*function\s*\*?\s*(\w+)\s*\(")
MAX_DAYS = 90


def git(d, *args, timeout=120):
    r = subprocess.run(["git", *args], cwd=d, capture_output=True, text=True, timeout=timeout)
    return r.stdout if r.returncode == 0 else ""


def unreleased_branches(d, base="origin/main", days=MAX_DAYS):
    """Ramas remotas feature/* y fix/* recientes que aún NO están fusionadas a `base`."""
    out = git(d, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short) %(committerdate:unix)",
              "refs/remotes/origin/feature", "refs/remotes/origin/fix")
    recent = []
    for line in out.splitlines():
        ref, _, ts = line.rpartition(" ")
        if ts.isdigit() and time.time() - int(ts) <= days * 86400:
            recent.append(ref)
    merged = {x.strip() for x in git(d, "branch", "-r", "--merged", base).splitlines()}
    return [r for r in recent if r not in merged]


def changed_files(d, base, branch):
    return [x for x in git(d, "diff", "--name-only", f"{base}...{branch}").splitlines() if x.strip()]


def named_paths(text):
    return sorted({m.group(0).lstrip("./") for m in PATH_RX.finditer(text or "")})


def _match(named, files):
    """Archivos de `files` que alguna de las rutas nombradas señala (ruta que termina igual, o mismo nombre de archivo de ≥ 8 letras)."""
    hit = []
    base_names = {os.path.basename(n) for n in named if len(os.path.basename(n)) >= 8}
    for f in files:
        if any(f.endswith(n) or n.endswith(f) for n in named) or os.path.basename(f) in base_names:
            hit.append(f)
    return hit


def removed_symbols(d, base, branch):
    out = git(d, "diff", "-U0", f"{base}...{branch}", "--", *CODE_GLOBS, timeout=180)
    removed, added = set(), set()
    for line in out.splitlines():
        m = FUNC_RX.match(line)
        if m:
            (removed if line.startswith("-") else added).add(m.group(1))
    return {s for s in removed - added if len(s) >= 6}


def uses_symbols(d, base, branch, symbols):
    """Líneas AGREGADAS por `branch` (respecto de base) que llaman a alguno de los símbolos: [(símbolo, archivo)]."""
    if not symbols:
        return []
    out = git(d, "diff", "-U0", f"{base}...{branch}", "--", *CODE_GLOBS, timeout=180)
    res, cur = [], None
    for line in out.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and not FUNC_RX.match(line):
            for s in symbols:
                if re.search(rf"\b{re.escape(s)}\s*\(", line):
                    res.append((s, cur))
    return sorted(set(res))


def card_of_branch(branch, cards_by_id):
    """id de tarjeta al que parece pertenecer la rama (el mayor número entre guiones que sea un id conocido), o None."""
    nums = [int(x) for x in re.findall(r"-(\d+)(?=-)", branch.split("/", 1)[-1] + "-")]
    known = [n for n in nums if n in cards_by_id]
    return max(known) if known else None


def check_card(card, text, repos, root, cards_by_id, base="origin/main", own_branches=None):
    """card: {"id", ...}; text: plan + descripción; repos: carpetas de repos bajo root; own_branches: {repo: 'origin/feature/...'} si ya tiene rama.
    Devuelve {"solapes": [...], "simbolos_retirados_usados": [...]}."""
    own_branches = own_branches or {}
    named = named_paths(text)
    solapes, simbolos = [], []
    for repo in repos:
        d = os.path.join(root, repo)
        if not os.path.isdir(d):
            continue
        mine = own_branches.get(repo)
        mine_files = changed_files(d, base, mine) if mine else []
        probe = mine_files if mine else named
        if not probe:
            continue
        for br in unreleased_branches(d, base):
            if br == mine:
                continue
            cid = card_of_branch(br, cards_by_id)
            if cid == card.get("id"):
                continue
            files = changed_files(d, base, br)
            hit = (sorted(set(mine_files) & set(files)) if mine else _match(named, files))
            if hit:
                other = cards_by_id.get(cid) or {}
                solapes.append({"repo": repo, "rama": br.replace("origin/", "", 1), "tarjeta_id": cid,
                                "tarjeta": other.get("title"), "columna": other.get("column"), "archivos": hit[:6]})
            if mine:
                syms = removed_symbols(d, base, br)
                for sym, f in uses_symbols(d, base, mine, syms):
                    simbolos.append({"repo": repo, "simbolo": sym, "retirado_en": br.replace("origin/", "", 1),
                                     "tarjeta_que_lo_retira": (cards_by_id.get(cid) or {}).get("title"), "usado_en": f})
    return {"solapes": solapes, "simbolos_retirados_usados": simbolos}
