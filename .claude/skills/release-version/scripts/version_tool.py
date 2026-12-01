#!/usr/bin/env python3
"""Herramienta de versionado del skill /release-version. Solo stdlib.

Subcomandos:
  current <ruta_repo>
      Versión actual del repo = max SemVer entre: los archivos de versión LEÍDOS DE
      origin/main (git show, nunca del working tree) y los tags v* locales y remotos.
      Imprime: version=X.Y.Z source=<de dónde salió el máximo>

  bump <X.Y.Z> <major|minor|patch>
      Imprime la versión incrementada.

  apply <ruta_worktree> <X.Y.Z>
      Escribe la versión en los archivos de versión del repo, DENTRO del worktree de
      liberación (guard: la ruta debe estar bajo .release-wt). En package.json solo
      toca el campo "version" (edición dirigida, byte a byte en lo demás); en un
      *version.json propio actualiza version/buildDate/gitCommit preservando el resto.

Exit codes: 1 uso/config · 5 guard violado · 9 la versión no incrementa · 10 red.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_config  # noqa: E402

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def git(repo, *args, check=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        # Nunca volcar stderr crudo de comandos remotos: puede contener la URL con PAT.
        die(f"git {' '.join(args[:2])} falló en {os.path.basename(repo)} (rc={r.returncode}).", code=10)
    return r


def parse_semver(text):
    m = SEMVER_RE.match(text.strip())
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def fmt(v):
    return ".".join(str(x) for x in v)


def repo_meta(repo_path):
    cfg = release_config.load_config()
    lv = cfg["liberar_version"]
    name = os.path.basename(os.path.abspath(repo_path))
    meta = lv["releasable_repos"].get(name)
    if not meta:
        die(f"{name} no está en liberar_version.releasable_repos.")
    return name, meta, lv


def versions_from_files(repo_path, meta, ref="origin/main"):
    """Lee la versión de cada archivo de versión tal como está en origin/main."""
    found = []
    for f in meta["version_files"]:
        r = git(repo_path, "show", f"{ref}:{f}", check=False)
        if r.returncode != 0:
            print(f"AVISO: {f} no existe en {ref} de {os.path.basename(repo_path)}.", file=sys.stderr)
            continue
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            print(f"AVISO: {f} en {ref} no es JSON válido.", file=sys.stderr)
            continue
        v = parse_semver(str(data.get("version", "")))
        if v:
            found.append((v, f"{f}@{ref}"))
    return found


def versions_from_tags(repo_path):
    found = []
    r = git(repo_path, "tag", "-l")
    for t in r.stdout.splitlines():
        v = parse_semver(t)
        if v and t.startswith("v"):
            found.append((v, f"tag local {t}"))
    r = git(repo_path, "ls-remote", "--tags", "origin", check=False)
    if r.returncode != 0:
        print("AVISO: no se pudieron listar los tags remotos (¿red?); se usan solo los locales.", file=sys.stderr)
        return found
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 2 or parts[1].endswith("^{}"):
            continue
        t = parts[1].replace("refs/tags/", "")
        v = parse_semver(t)
        if v and t.startswith("v"):
            found.append((v, f"tag remoto {t}"))
    return found


def cmd_current(repo_path):
    name, meta, _ = repo_meta(repo_path)
    candidates = versions_from_files(repo_path, meta) + versions_from_tags(repo_path)
    if not candidates:
        die(f"No se encontró ninguna versión SemVer en archivos ni tags de {name}.", code=9)
    best, source = max(candidates, key=lambda c: c[0])
    print(f"version={fmt(best)} source={source}")


def cmd_bump(base, kind):
    v = parse_semver(base)
    if not v:
        die(f"'{base}' no es SemVer X.Y.Z.", code=9)
    major, minor, patch = v
    if kind == "major":
        out = (major + 1, 0, 0)
    elif kind == "minor":
        out = (major, minor + 1, 0)
    elif kind in ("patch", "fix"):
        out = (major, minor, patch + 1)
    else:
        die("El tipo debe ser major|minor|patch.")
    print(fmt(out))


def detect_indent(raw):
    for line in raw.splitlines()[1:]:
        stripped = line.lstrip(" ")
        if stripped and line != stripped:
            return len(line) - len(stripped)
    return 4


def apply_version_json(path, version, project_default, git_commit):
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    data = json.loads(raw)
    data["version"] = version
    data.setdefault("project", project_default)
    data["buildDate"] = datetime.now().astimezone().isoformat(timespec="seconds")
    data["gitCommit"] = git_commit
    indent = detect_indent(raw)
    out = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(out)
    os.replace(tmp, path)


def apply_package_json(path, version):
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    new, n = re.subn(r'("version"\s*:\s*")[^"]+(")', rf"\g<1>{version}\g<2>", raw, count=1)
    if n != 1:
        die(f"No se encontró el campo version en {path}.", code=5)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, path)


def cmd_apply(wt_path, version):
    wt_path = os.path.abspath(wt_path)
    if "/.release-wt/" not in wt_path + "/":
        die(f"guard — {wt_path} no es un worktree de liberación (.release-wt).", code=5)
    if not parse_semver(version):
        die(f"'{version}' no es SemVer X.Y.Z.", code=9)
    name, meta, _ = repo_meta(wt_path)
    git_commit = git(wt_path, "rev-parse", "--short", "HEAD").stdout.strip()
    written = []
    for f in meta["version_files"]:
        path = os.path.join(wt_path, f)
        if not os.path.exists(path):
            die(f"{f} no existe en el worktree {wt_path}.", code=5)
        if os.path.basename(f) == "package.json":
            apply_package_json(path, version)
        else:
            apply_version_json(path, version, name, git_commit)
        written.append(f)
    print(f"RESULT repo={name} version={version} gitCommit={git_commit} files={','.join(written)} status=applied")


def main():
    if len(sys.argv) < 2:
        die("Uso: version_tool.py current <repo> | bump <ver> <tipo> | apply <worktree> <ver>")
    cmd = sys.argv[1]
    if cmd == "current" and len(sys.argv) == 3:
        cmd_current(sys.argv[2])
    elif cmd == "bump" and len(sys.argv) == 4:
        cmd_bump(sys.argv[2], sys.argv[3])
    elif cmd == "apply" and len(sys.argv) == 4:
        cmd_apply(sys.argv[2], sys.argv[3])
    else:
        die("Uso: version_tool.py current <repo> | bump <ver> <tipo> | apply <worktree> <ver>")


if __name__ == "__main__":
    main()
