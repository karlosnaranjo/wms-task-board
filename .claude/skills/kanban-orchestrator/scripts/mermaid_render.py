#!/usr/bin/env python3
"""Helpers compartidos para renderizar bloques ```mermaid``` de un .md a PNG con mmdc.

Usado por `plan_to_pdf.py` (los reemplaza inline por `![](png)` antes de pasar por pandoc) y
por `qa_md_to_xlsx.py` (los extrae a una lista de PNGs aparte, para insertarlos como imagen en
la Hoja "Resumen" del Excel de QA Consultor).

Requiere `@mermaid-js/mermaid-cli` instalado en la raíz del repo (`npm install`) más un
Chromium local (el de Playwright, si el proyecto ya lo instaló para otro propósito, o el de
puppeteer/el sistema). No instala nada por su cuenta — si falta algo, aborta con
instrucciones claras.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

# Raíz del repo = 4 niveles arriba (.../task-board/.claude/skills/<skill>/scripts/)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))

MERMAID_BLOCK_RE = re.compile(r"^[ \t]{0,3}```[ \t]*mermaid[^\n]*\n(.*?)^[ \t]{0,3}```[ \t]*$",
                              re.MULTILINE | re.DOTALL)


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def find_mmdc():
    local = os.path.join(REPO_ROOT, "node_modules", ".bin", "mmdc")
    if os.path.exists(local):
        return local
    return shutil.which("mmdc")


def find_chromium():
    """Ejecutable de Chromium para mmdc/puppeteer, sin descargar nada nuevo."""
    env = os.environ.get("PUPPETEER_EXECUTABLE_PATH")
    if env and os.path.exists(env):
        return env
    candidates = []
    home = os.path.expanduser("~")
    # Chrome que puppeteer haya instalado por su cuenta
    candidates += sorted(glob.glob(os.path.join(home, ".cache", "puppeteer",
                                                "chrome*", "*", "chrome-*", "chrome")), reverse=True)
    # Chromium de Playwright, si algún otro tooling de este workspace ya lo instaló — el
    # sufijo de versión cambia, el más nuevo primero
    candidates += sorted(glob.glob(os.path.join(home, ".cache", "ms-playwright",
                                                "chromium-*", "chrome-linux*", "chrome")), reverse=True)
    # Chromium/Chrome del sistema
    for name in ("chromium", "chromium-browser", "google-chrome"):
        w = shutil.which(name)
        if w:
            candidates.append(w)
    return candidates[0] if candidates else None


def _require_mmdc_and_chromium():
    mmdc = find_mmdc()
    if not mmdc:
        die(
            "El documento tiene diagramas Mermaid pero mmdc no está disponible. "
            f"Instalar con: cd {REPO_ROOT} && PUPPETEER_SKIP_DOWNLOAD=true npm install"
        )
    chromium = find_chromium()
    if not chromium:
        die(
            "El documento tiene diagramas Mermaid pero no hay ningún Chromium local para "
            "renderizarlos. Opciones: instalar los navegadores de Playwright "
            "(npx playwright install chromium) o npx puppeteer browsers install chrome"
        )
    return mmdc, chromium


def _mmdc_config(tmpdir, chromium):
    pptr_cfg = os.path.join(tmpdir, "puppeteer.json")
    with open(pptr_cfg, "w") as f:
        json.dump({"executablePath": chromium, "args": ["--no-sandbox"]}, f)
    return pptr_cfg


def render_block_to_png(mermaid_src, out_png, mmdc, pptr_cfg, idx="?"):
    mmd_path = os.path.splitext(out_png)[0] + ".mmd"
    with open(mmd_path, "w") as f:
        f.write(mermaid_src)
    try:
        subprocess.run(
            [mmdc, "-i", mmd_path, "-o", out_png, "-p", pptr_cfg,
             "-s", "2", "-b", "white", "--quiet"],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as e:
        die(f"mmdc falló renderizando el diagrama Mermaid #{idx}:\n{e.stderr or e.stdout}")
    if not os.path.exists(out_png):
        die(f"mmdc no produjo la imagen del diagrama Mermaid #{idx}")


def render_mermaid_blocks_inline(md_text, tmpdir):
    """Usado por plan_to_pdf.py: reemplaza cada bloque ```mermaid``` por ![Diagrama N](png)."""
    blocks = MERMAID_BLOCK_RE.findall(md_text)
    if not blocks:
        return md_text

    mmdc, chromium = _require_mmdc_and_chromium()
    pptr_cfg = _mmdc_config(tmpdir, chromium)
    counter = [0]

    def replace(match):
        counter[0] += 1
        idx = counter[0]
        png_path = os.path.join(tmpdir, f"diagram-{idx}.png")
        render_block_to_png(match.group(1), png_path, mmdc, pptr_cfg, idx)
        return f"![Diagrama {idx}]({png_path})"

    return MERMAID_BLOCK_RE.sub(replace, md_text)


def extract_and_render_mermaid(md_text, tmpdir):
    """Usado por qa_md_to_xlsx.py: quita los bloques ```mermaid``` del texto y devuelve
    (texto_sin_mermaid, [rutas_png_en_orden])."""
    blocks = MERMAID_BLOCK_RE.findall(md_text)
    if not blocks:
        return md_text, []

    mmdc, chromium = _require_mmdc_and_chromium()
    pptr_cfg = _mmdc_config(tmpdir, chromium)
    png_paths = []

    def replace(match):
        idx = len(png_paths) + 1
        png_path = os.path.join(tmpdir, f"diagram-{idx}.png")
        render_block_to_png(match.group(1), png_path, mmdc, pptr_cfg, idx)
        png_paths.append(png_path)
        return ""

    text = MERMAID_BLOCK_RE.sub(replace, md_text)
    return text, png_paths
