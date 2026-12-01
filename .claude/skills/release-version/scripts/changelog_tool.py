#!/usr/bin/env python3
"""Inserción idempotente de la sección de una versión en CHANGELOG.md. Solo stdlib.

Uso:
  changelog_tool.py insert <ruta_worktree> --version X.Y.Z --date YYYY-MM-DD --items <fragmento.md>

El fragmento contiene los ítems aprobados por el usuario (Fase 4), cada uno con la
estructura del módulo de versionado del admin:

    ### <Título del cambio en lenguaje de negocio>
    - **Tipo:** feat|fix|perf|refactor|docs|chore|breaking

    <Descripción en español, no técnica.>

Comportamiento:
  - Si el CHANGELOG no tiene la sección `## [X.Y.Z]`, la inserta antes de la primera
    cabecera `## [` existente (o al final del header si no hay ninguna).
  - Si la sección YA existe (re-ejecución tras un fallo), hace merge: solo añade los
    ítems cuyo `### Título` no esté ya dentro de esa sección. Nunca duplica.
  - Crea el archivo con header Keep a Changelog en español si no existe.
  - Escritura atómica (tmp + rename). Guard: solo opera bajo .release-wt.

Exit codes: 1 uso · 5 guard violado.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_config  # noqa: E402

VERSION_HEADER_RE = re.compile(r"^## \[", re.MULTILINE)


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def default_header(repo_name):
    return (
        f"# Changelog - {repo_name}\n\n"
        "Todos los cambios notables de este proyecto se documentan en este archivo.\n\n"
        "El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)\n"
        "y este proyecto sigue [Versionado Semántico](https://semver.org/lang/es/).\n\n"
    )


def split_items(fragment):
    """Divide el fragmento en ítems por cabecera ### y devuelve [(titulo, bloque)]."""
    items = []
    current_title, current_lines = None, []
    for line in fragment.splitlines():
        if line.startswith("### "):
            if current_title is not None:
                items.append((current_title, "\n".join(current_lines).strip()))
            current_title = line[4:].strip()
            current_lines = [line]
        elif current_title is not None:
            if line.strip() == "---":
                continue  # los separadores los pone esta herramienta
            current_lines.append(line)
    if current_title is not None:
        items.append((current_title, "\n".join(current_lines).strip()))
    if not items:
        die("El fragmento de ítems no contiene ninguna cabecera '### '.")
    return items


def render_items(items):
    return "".join(block + "\n\n---\n\n" for _, block in items)


def insert(changelog_path, repo_name, version, date, items):
    if os.path.exists(changelog_path):
        with open(changelog_path, encoding="utf-8") as f:
            content = f.read()
    else:
        content = default_header(repo_name)

    section_re = re.compile(rf"^## \[{re.escape(version)}\][^\n]*\n", re.MULTILINE)
    sec = section_re.search(content)

    if sec:
        # Merge: añadir solo los ítems que no estén ya en la sección
        start = sec.end()
        nxt = VERSION_HEADER_RE.search(content, start)
        end = nxt.start() if nxt else len(content)
        section_body = content[start:end]
        missing = [(t, b) for t, b in items if f"### {t}" not in section_body]
        if not missing:
            return 0
        addition = render_items(missing)
        if not section_body.endswith("\n\n"):
            addition = ("\n" if section_body.endswith("\n") else "\n\n") + addition
        content = content[:end] + addition + content[end:]
        added = len(missing)
    else:
        block = f"## [{version}] - {date}\n\n" + render_items(items)
        first = VERSION_HEADER_RE.search(content)
        if first:
            content = content[:first.start()] + block + content[first.start():]
        else:
            if not content.endswith("\n\n"):
                content = content.rstrip("\n") + "\n\n"
            content += block
        added = len(items)

    tmp = changelog_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, changelog_path)
    return added


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["insert"])
    p.add_argument("worktree")
    p.add_argument("--version", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--items", required=True, help="ruta al fragmento .md con los ítems aprobados")
    args = p.parse_args()

    wt = os.path.abspath(args.worktree)
    if "/.release-wt/" not in wt + "/":
        die(f"guard — {wt} no es un worktree de liberación (.release-wt).", code=5)
    if not re.match(r"^\d+\.\d+\.\d+$", args.version):
        die(f"'{args.version}' no es SemVer X.Y.Z (sin prefijo v).")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", args.date):
        die(f"'{args.date}' no es una fecha YYYY-MM-DD.")

    cfg = release_config.load_config()
    lv = cfg["liberar_version"]
    repo_name = os.path.basename(wt)
    meta = lv["releasable_repos"].get(repo_name)
    if not meta:
        die(f"{repo_name} no está en liberar_version.releasable_repos.")

    with open(args.items, encoding="utf-8") as f:
        fragment = f.read()
    items = split_items(fragment)

    changelog_path = os.path.join(wt, meta["changelog"])
    added = insert(changelog_path, repo_name, args.version, args.date, items)
    print(f"RESULT repo={repo_name} version={args.version} items_added={added} "
          f"items_total={len(items)} file={meta['changelog']} status=inserted")


if __name__ == "__main__":
    main()
