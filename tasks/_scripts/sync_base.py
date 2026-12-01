#!/usr/bin/env python3
"""Actualiza un repo de producto (back o front) a una version nueva de kreanet-base, por bloques.

Se ejecuta DENTRO del repo del producto, con `--base-src <ruta|url>` del repo de la base. Trae las etiquetas
`vX.Y.Z` del origen a `refs/base-tags/` (solo lectura del origen) y trabaja con `git diff`/`git apply --3way`.
Subcomandos: list, apply, finish, card. Biblioteca estandar, sin shell.
Salida: 0 ok, 2 uso/validacion, 3 conflictos al aplicar un bloque.
"""
import argparse
import json
import os
import re
import subprocess
import sys

TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
SECURITY_RE = re.compile(r"security:|fix\(security\)|\[security\]", re.IGNORECASE)
REF_PREFIX = "refs/base-tags/"
PRODUCTS = "src/products/"
ALLOWED_PRODUCTS = ("src/products/index.ts", "src/products/example/")
# Nunca se aplica por parche: el agente lo mezcla a mano (index.ts) o es del producto.
NEVER_APPLY_EXACT = ("src/products/index.ts", "BASE_VERSION")


class SyncError(Exception):
    """Error de uso o validacion (exit 2)."""


def git(args, check=True, input_text=None):
    res = subprocess.run(["git"] + args, capture_output=True, text=True, input=input_text)
    if check and res.returncode != 0:
        raise SyncError("git %s fallo: %s" % (" ".join(args[:2]), res.stderr.strip()))
    return res


def tag_key(tag):
    return tuple(int(x) for x in TAG_RE.match(tag).groups())


def norm(version):
    version = version.strip()
    if not version.startswith("v"):
        version = "v" + version
    if not TAG_RE.match(version):
        raise SyncError("version invalida: %s (esperada vX.Y.Z)" % version)
    return version


def current_version():
    try:
        with open("BASE_VERSION") as fh:
            return norm(fh.read())
    except FileNotFoundError:
        raise SyncError("no hay BASE_VERSION en el directorio actual (ejecutar dentro del repo del producto)")


def fetch_tags(src):
    git(["fetch", "-q", "--force", "--no-tags", src, "+refs/tags/*:%s*" % REF_PREFIX])
    out = git(["for-each-ref", "--format=%(refname)", REF_PREFIX]).stdout.split()
    tags = [r[len(REF_PREFIX):] for r in out if TAG_RE.match(r[len(REF_PREFIX):])]
    return sorted(tags, key=tag_key)


def pending_tags(src, to):
    cur = current_version()
    tags = fetch_tags(src)
    if to:
        to = norm(to)
        if to not in tags:
            raise SyncError("la etiqueta %s no existe en el origen" % to)
    newer = [t for t in tags if tag_key(t) > tag_key(cur) and (not to or tag_key(t) <= tag_key(to))]
    return cur, newer


def ref(tag):
    return REF_PREFIX + tag


def changed_files(a, b):
    out = git(["diff", "--name-status", "--no-renames", "%s..%s" % (ref(a), ref(b))]).stdout
    files = []
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        files.append((status, path))
    return files


def block_of(path):
    if path.startswith("src/"):
        parts = path.split("/")
        if len(parts) > 2:
            return "/".join(parts[:2])
        return "src"
    if path.startswith("database/") or "/migrations/" in path or path.startswith("migrations/"):
        return "database"
    if path.startswith("docs/") or path.endswith(".md"):
        return "docs"
    return "otros"


def product_path_ok(path):
    return path.startswith(ALLOWED_PRODUCTS[0]) or path.startswith(ALLOWED_PRODUCTS[1])


def build_blocks(cur, to):
    """Bloques del rango cur..to. Cada uno: name, files, applicable (rutas), manual, ignored."""
    blocks = {}
    for status, path in changed_files(cur, to):
        if path in ("BASE_VERSION",):
            continue
        b = blocks.setdefault(block_of(path), {"files": [], "applicable": [], "manual": [], "ignored": []})
        b["files"].append({"status": status, "path": path})
        if path.startswith(PRODUCTS) and not product_path_ok(path):
            b["ignored"].append(path)
        elif path in NEVER_APPLY_EXACT:
            b["manual"].append(path)
        else:
            b["applicable"].append(path)
    order = ["src", "database", "docs", "otros"]
    names = sorted(blocks, key=lambda n: (order.index(n) if n in order else -1, n))
    return [dict(name=n, index=i + 1, **blocks[n]) for i, n in enumerate(names)]


def has_security(cur, tags):
    prev = cur
    for t in tags:
        msgs = git(["log", "--format=%s%n%b", "%s..%s" % (ref(prev), ref(t))]).stdout
        note = git(["for-each-ref", "--format=%(contents)", "refs/base-tags/" + t]).stdout
        if SECURITY_RE.search(msgs) or "[security]" in note.lower():
            return True
        prev = t
    return False


def cmd_list(args):
    cur, tags = pending_tags(args.base_src, args.to)
    result = {"current": cur, "target": tags[-1] if tags else cur, "tags": [], "blocks": [], "security": False}
    if tags:
        prev = cur
        for t in tags:
            result["tags"].append({"tag": t, "files": [{"status": s, "path": p} for s, p in changed_files(prev, t)]})
            prev = t
        result["blocks"] = build_blocks(cur, tags[-1])
        result["security"] = has_security(cur, tags)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if not tags:
        print("Al dia: BASE_VERSION %s, sin versiones posteriores." % cur)
        return 0
    if result["security"]:
        print("SEGURIDAD: actualizar todos los productos")
    print("Actual %s -> destino %s (%s)" % (cur, result["target"], ", ".join(tags)))
    for b in result["blocks"]:
        print("\nBloque %d: %s (%d archivos)" % (b["index"], b["name"], len(b["files"])))
        for f in b["files"]:
            print("  %s %s" % (f["status"], f["path"]))
        for p in b["manual"]:
            print("  AVISO: %s se mezcla a mano, no se aplica por parche" % p)
        for p in b["ignored"]:
            print("  AVISO: %s ignorado (la base solo puede tocar src/products/index.ts y src/products/example/)" % p)
    return 0


def cmd_apply(args):
    cur, tags = pending_tags(args.base_src, args.to)
    if not tags:
        raise SyncError("no hay versiones posteriores a %s" % cur)
    blocks = build_blocks(cur, tags[-1])
    match = [b for b in blocks if b["index"] == args.block]
    if not match:
        raise SyncError("bloque %d inexistente (hay %d)" % (args.block, len(blocks)))
    b = match[0]
    if not b["applicable"]:
        print("Bloque %d (%s): nada que aplicar por parche." % (b["index"], b["name"]))
        return 0
    patch = git(["diff", "--binary", "%s..%s" % (ref(cur), ref(tags[-1])), "--"] + b["applicable"]).stdout
    res = git(["apply", "--3way", "--whitespace=nowarn", "-"], check=False, input_text=patch)
    conflicts = res.returncode != 0 or "conflict" in res.stderr.lower()
    if res.stderr.strip():
        print(res.stderr.strip(), file=sys.stderr)
    if conflicts:
        print("CONFLICTOS en el bloque %d (%s): resolver las marcas <<<<<<< y continuar." % (b["index"], b["name"]))
        return 3
    print("Bloque %d (%s) aplicado sin commit (%d archivos)." % (b["index"], b["name"], len(b["applicable"])))
    return 0


def conflict_marks():
    files = git(["ls-files", "--cached", "--others", "--exclude-standard"]).stdout.split("\n")
    found = set()
    for p in files:
        if not p or p == "BASE_VERSION" or not os.path.isfile(p):
            continue
        try:
            with open(p, errors="ignore") as fh:
                if any(line.startswith("<<<<<<< ") for line in fh):
                    found.add(p)
        except OSError:
            pass
    return sorted(found)


def cmd_finish(args):
    to = norm(args.to)
    marks = conflict_marks()
    if marks:
        print("Hay marcas de conflicto en: %s. No se actualiza BASE_VERSION." % ", ".join(marks), file=sys.stderr)
        return 3
    fetch_tags(args.base_src)
    if git(["rev-parse", "--verify", "-q", ref(to)], check=False).returncode != 0:
        raise SyncError("la etiqueta %s no existe en el origen" % to)
    with open("BASE_VERSION", "w") as fh:
        fh.write(to.lstrip("v") + "\n")
    print("BASE_VERSION = %s" % to.lstrip("v"))
    return 0


def cmd_card(args):
    to = norm(args.to)
    cur, tags = pending_tags(args.base_src, to)
    lines = ["Actualizar a la base %s" % to, ""]
    print("Titulo: actualizar a la base %s" % to)
    desc = ["Producto: %s" % args.product] if args.product else []
    desc.append("Version actual: %s -> %s" % (cur, to))
    if tags:
        if has_security(cur, tags):
            desc.append("SEGURIDAD: actualizar todos los productos")
        desc.append("Resumen de cambios por bloque:")
        for b in build_blocks(cur, tags[-1]):
            desc.append("- %s: %d archivos" % (b["name"], len(b["files"])))
    desc.append("")
    desc.append("Ejecutar: /sync-base --to %s" % to)
    del lines
    print("Descripcion:")
    print("\n".join(desc))
    return 0


def build_parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("list", "apply", "finish", "card"):
        s = sub.add_parser(name)
        s.add_argument("--base-src", required=True, help="ruta o URL del repo de la base")
        if name in ("list", "apply"):
            s.add_argument("--to")
        if name == "list":
            s.add_argument("--json", action="store_true")
        if name == "apply":
            s.add_argument("--block", type=int, required=True)
        if name in ("finish", "card"):
            s.add_argument("--to", required=True)
        if name == "card":
            s.add_argument("--product")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return {"list": cmd_list, "apply": cmd_apply, "finish": cmd_finish, "card": cmd_card}[args.cmd](args)
    except SyncError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
