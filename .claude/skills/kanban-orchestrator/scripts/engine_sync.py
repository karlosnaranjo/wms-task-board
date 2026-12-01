#!/usr/bin/env python3
"""Sincroniza el motor común desde una fuente hacia un task-board consumidor.

Solo biblioteca estándar. Comandos: status | sync [--apply] [--force] [--prune] | lock.
La fuente es una carpeta con su engine-manifest.json o una URL git (clon superficial
temporal). Registra versión y hashes en engine-lock.json. Exit 2 = error de uso/fuente.
"""
import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine_manifest as em  # noqa: E402

LOCK = "engine-lock.json"


class SyncError(Exception):
    pass


def redact(text):
    """Quita credenciales de una URL (user:pass@) antes de imprimirla o guardarla."""
    if "://" not in text:
        return text
    parts = urllib.parse.urlsplit(text)
    if "@" in parts.netloc:
        host = parts.netloc.rsplit("@", 1)[1]
        parts = parts._replace(netloc=host)
    return urllib.parse.urlunsplit(parts)


def _safe_rel(rel):
    norm = rel.replace("\\", "/")
    if os.path.isabs(norm) or norm.startswith("/") or ".." in norm.split("/"):
        raise SyncError(f"ruta no permitida: {rel}")
    return norm


def _dest(root, rel):
    path = os.path.join(root, _safe_rel(rel))
    real_root = os.path.realpath(root)
    if os.path.commonpath([real_root, os.path.realpath(path)]) != real_root:
        raise SyncError(f"ruta fuera de la raíz: {rel}")
    return path


def _sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_lock(root):
    path = os.path.join(root, LOCK)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SyncError(f"{LOCK} inválido ({exc})")
    if not isinstance(data, dict) or not isinstance(data.get("files", {}), dict):
        raise SyncError(f"{LOCK} inválido")
    return data


def write_lock(root, version, source, files):
    data = {"schema_version": 1, "engine_version": version, "source": source,
            "files": dict(sorted(files.items()))}
    with open(os.path.join(root, LOCK), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def _is_url(source):
    return not os.path.isdir(source) and ("://" in source or source.startswith("git@"))


@contextlib.contextmanager
def open_source(source, ref):
    """Entrega la carpeta local de la fuente (clona y borra el temporal si es URL)."""
    if not _is_url(source):
        if not os.path.isdir(source):
            raise SyncError(f"la fuente no existe: {redact(source)}")
        yield os.path.abspath(source)
        return
    tmp = tempfile.mkdtemp(prefix="engsrc-")
    try:
        cmd = ["git", "clone", "--depth", "1", "--quiet"]
        if ref:
            cmd += ["--branch", ref]
        cmd += ["--", source, os.path.join(tmp, "src")]
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SyncError(f"no se pudo clonar {redact(source)} ({type(exc).__name__})")
        if res.returncode != 0:
            raise SyncError(f"no se pudo clonar {redact(source)}")
        yield os.path.join(tmp, "src")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_source(src_dir):
    try:
        manifest = em.load_manifest(src_dir)
        files = em.engine_files(src_dir)
    except ValueError as exc:
        raise SyncError(f"fuente sin manifiesto válido: {exc}")
    return manifest, [_safe_rel(f) for f in files]


def compare(root, src_dir, src_files, lock):
    """Devuelve (lista de (estado, ruta), rutas del bloqueo que ya no están en la fuente)."""
    locked = (lock or {}).get("files", {})
    rows = []
    for rel in src_files:
        local = _dest(root, rel)
        if not os.path.isfile(local):
            rows.append(("MISSING" if rel in locked else "ADDED", rel))
            continue
        lhash = _sha(local)
        if lhash == _sha(os.path.join(src_dir, rel)):
            rows.append(("OK", rel))
        elif rel in locked and lhash != locked[rel]:
            rows.append(("LOCAL_EDIT", rel))
        else:
            rows.append(("CHANGED", rel))
    gone = sorted(r for r in locked if r not in set(src_files))
    return rows, gone


def _copy(src_dir, root, rel):
    src, dst = os.path.join(src_dir, rel), _dest(root, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, os.stat(src).st_mode & 0o777)


def run(args):
    root = os.path.abspath(args.root or em.default_root())
    lock = read_lock(root)
    source = args.source or (lock or {}).get("source")
    if not source:
        raise SyncError("falta --source y no hay fuente guardada en " + LOCK)
    with open_source(source, args.ref) as src_dir:
        manifest, src_files = load_source(src_dir)
        saved = redact(source if _is_url(source) else os.path.abspath(source))
        rows, gone = compare(root, src_dir, src_files, lock)
        version = manifest["engine_version"]
        if args.cmd == "status":
            for state, rel in rows:
                print(f"{state} {rel}")
            for rel in gone:
                print(f"REMOVED {rel}")
            return 0 if all(s == "OK" for s, _ in rows) and not gone else 1
        if args.cmd == "lock":
            files = {r: _sha(_dest(root, r)) for r in src_files if os.path.isfile(_dest(root, r))}
            write_lock(root, version, saved, files)
            print(f"LOCKED {len(files)} archivos (versión {version})")
            return 0
        return _sync(args, root, src_dir, rows, gone, lock, version, saved)


def _sync(args, root, src_dir, rows, gone, lock, version, saved):
    code, newfiles = 0, dict((lock or {}).get("files", {}))
    for state, rel in rows:
        if state == "OK":
            newfiles[rel] = _sha(_dest(root, rel))
            continue
        if state == "LOCAL_EDIT" and not args.force:
            print(("WOULD_SKIP " if not args.apply else "SKIPPED_LOCAL_EDIT ") + rel)
            code = 1
            continue
        if not args.apply:
            print(f"WOULD_COPY {rel}")
            continue
        _copy(src_dir, root, rel)
        newfiles[rel] = _sha(_dest(root, rel))
        print(f"COPIED {rel}")
    for rel in gone:
        if not args.prune:
            continue
        if not args.apply:
            print(f"WOULD_PRUNE {rel}")
            continue
        path = _dest(root, rel)
        if os.path.isfile(path):
            os.remove(path)
        newfiles.pop(rel, None)
        print(f"PRUNED {rel}")
    if args.apply:
        write_lock(root, version, saved, newfiles)
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source")
    parser.add_argument("--ref")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("lock")
    sp = sub.add_parser("sync")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp.add_argument("--prune", action="store_true")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except SyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
