#!/usr/bin/env python3
"""Lee engine-manifest.json: qué archivos son motor común y su hash sha256.

Solo biblioteca estándar. Raíz = --root (por omisión la raíz del repo del script).
Comandos: list | hashes | validate (exit 2 con una línea por error).
"""
import argparse
import hashlib
import json
import os
import re
import sys

MANIFEST = "engine-manifest.json"
_LISTS = ("include", "exclude", "project_owned")
_EXCEPT = " salvo "


def default_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", "..", ".."))


def load_manifest(root):
    path = os.path.join(root, MANIFEST)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise ValueError(f"{path}: no se puede leer ({exc.strerror})")
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: JSON inválido ({exc})")
    if not isinstance(data, dict):
        raise ValueError(f"{path}: debe ser un objeto")
    for key in ("schema_version", "engine_version") + _LISTS:
        if key not in data:
            raise ValueError(f"{path}: falta la clave '{key}'")
    if isinstance(data["schema_version"], bool) or not isinstance(data["schema_version"], int):
        raise ValueError(f"{path}: 'schema_version' debe ser entero")
    if not isinstance(data["engine_version"], str) or not data["engine_version"]:
        raise ValueError(f"{path}: 'engine_version' debe ser texto no vacío")
    for key in _LISTS:
        val = data[key]
        if not isinstance(val, list) or not all(isinstance(v, str) and v for v in val):
            raise ValueError(f"{path}: '{key}' debe ser una lista de textos no vacíos")
    return data


def _glob_re(pattern):
    """`**/` = cero o más carpetas; `**` = cualquier cosa; `*` y `?` no cruzan '/'."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _matcher(patterns):
    """Cada patrón admite excepciones: '<glob> salvo <glob>[ salvo <glob>]'."""
    rules = []
    for pat in patterns:
        main, *exc = pat.split(_EXCEPT)
        rules.append((_glob_re(main.strip()), [_glob_re(e.strip()) for e in exc]))

    def match(rel):
        return any(m.match(rel) and not any(e.match(rel) for e in exc) for m, exc in rules)

    return match


def _all_files(root):
    found = []
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d != ".git" and not os.path.islink(os.path.join(base, d))]
        for name in files:
            full = os.path.join(base, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            found.append(os.path.relpath(full, root).replace(os.sep, "/"))
    return found


def engine_files(root):
    manifest = load_manifest(root)
    inc, exc = _matcher(manifest["include"]), _matcher(manifest["exclude"])
    return sorted(r for r in _all_files(root) if inc(r) and not exc(r))


def file_hashes(root):
    result = {}
    for rel in engine_files(root):
        digest = hashlib.sha256()
        with open(os.path.join(root, rel), "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        result[rel] = digest.hexdigest()
    return result


def overlaps(root):
    owned = _matcher(load_manifest(root)["project_owned"])
    return [r for r in engine_files(root) if owned(r)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=default_root())
    parser.add_argument("command", choices=("list", "hashes", "validate"))
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    try:
        if args.command == "list":
            print("\n".join(engine_files(root)))
        elif args.command == "hashes":
            print(json.dumps(file_hashes(root), indent=2, sort_keys=True))
        else:
            errors = [f"{r}: es motor y a la vez project_owned" for r in overlaps(root)]
            if errors:
                print("\n".join(errors))
                return 2
    except ValueError as exc:
        print(str(exc))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
