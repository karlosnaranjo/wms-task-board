#!/usr/bin/env python3
"""check_versions.py — verifica que back y front lleven la MISMA versión (versión unificada).

Lee los repos de `liberar_version.releasable_repos` (config.local.json) y compara la versión
de sus archivos de versión (package.json). Cada repo se lee del disco (checkout o worktree) o,
con `--ref REF`, del contenido de ese ref de git (por ejemplo `origin/main`), sin tocar el disco.

Uso:
  check_versions.py [--ref REF] [--worktrees]
    --ref REF     lee las versiones de REF en cada repo (ej. origin/main)
    --worktrees   lee los worktrees de liberación (.release-wt) en vez de los checkouts

Salida: líneas VERSION_<repo>=X.Y.Z y una línea final `RESULT status=ok|fail`.
Con version_mode=per_repo no exige igualdad: imprime `RESULT status=ok mode=per_repo`.
Exit codes: 0 todo coincide · 1 versiones distintas · 2 no se pudo leer algo.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_config  # noqa: E402

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def read_file(repo_dir, rel, ref):
    if ref:
        r = subprocess.run(["git", "-C", repo_dir, "show", f"{ref}:{rel}"], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None
    path = os.path.join(repo_dir, rel)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="")
    ap.add_argument("--worktrees", action="store_true")
    a = ap.parse_args()

    cfg = release_config.load_config()
    lv = cfg["liberar_version"]
    wt_root = os.path.join(release_config.SERVICES_ROOT, lv["worktree_root"])

    found = {}
    for name in release_config.ordered_repos(lv):
        repo_dir = os.path.join(wt_root, name) if a.worktrees else os.path.join(release_config.SERVICES_ROOT, name)
        for rel in lv["releasable_repos"][name]["version_files"]:
            raw = read_file(repo_dir, rel, a.ref)
            if raw is None:
                print(f"ERROR: no se pudo leer {rel} de {name}.", file=sys.stderr)
                return 2
            try:
                version = str(json.loads(raw).get("version", ""))
            except json.JSONDecodeError:
                print(f"ERROR: {rel} de {name} no es JSON válido.", file=sys.stderr)
                return 2
            if not SEMVER.match(version):
                print(f"ERROR: {rel} de {name} no tiene una versión X.Y.Z (leí {version!r}).", file=sys.stderr)
                return 2
            found[f"{name}:{rel}"] = version
            print(f"VERSION_{name}={version} ({rel})")

    if release_config.version_mode(cfg) == "per_repo":
        print("RESULT status=ok mode=per_repo")
        return 0

    distinct = sorted(set(found.values()))
    ok = len(distinct) == 1
    if not ok:
        print(f"ERROR: las versiones no coinciden: {found}")
    print(f"RESULT status={'ok' if ok else 'fail'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
