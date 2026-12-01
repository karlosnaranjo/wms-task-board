#!/usr/bin/env python3
"""Convierte un .md del task-board (plan/*.md, qa/**/*.md) a PDF con estilos.

Uso: plan_to_pdf.py <documento.md> [salida.pdf]

Los bloques ```mermaid se renderizan como imagen (PNG) antes de la conversión, para que
en el PDF se vea el diagrama y no el código fuente.

Requiere `pandoc` y `weasyprint` en PATH (instalados a nivel sistema, ver SKILL.md) y,
solo si el documento tiene diagramas Mermaid, `@mermaid-js/mermaid-cli` instalado en la
raíz del repo (`npm install`) más un Chromium local (ver mermaid_render.py). No instala
nada por su cuenta — si falta algo, aborta con instrucciones claras.
"""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mermaid_render import die, render_mermaid_blocks_inline

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CSS_PATH = os.path.join(SCRIPT_DIR, "..", "templates", "plan_pdf.css")


def check_tools():
    missing = [t for t in ("pandoc", "weasyprint") if shutil.which(t) is None]
    if missing:
        die(
            "Faltan herramientas en PATH: " + ", ".join(missing) +
            ". Instalar con: sudo apt-get install -y pandoc weasyprint"
        )


def convert(md_path, pdf_path):
    if not os.path.exists(md_path):
        die(f"no existe {md_path}")
    if not os.path.exists(CSS_PATH):
        die(f"no existe la plantilla de estilos {CSS_PATH}")

    title = os.path.splitext(os.path.basename(md_path))[0]
    tmpdir = tempfile.mkdtemp(prefix="plan_to_pdf_")
    html_path = os.path.join(tmpdir, "document.html")
    try:
        with open(md_path) as f:
            md_text = f.read()
        md_text = render_mermaid_blocks_inline(md_text, tmpdir)
        processed_md = os.path.join(tmpdir, "document.md")
        with open(processed_md, "w") as f:
            f.write(md_text)
        subprocess.run(
            [
                "pandoc", processed_md,
                "-f", "markdown",
                "-t", "html5",
                "--standalone",
                "--metadata", f"title={title}",
                "-o", html_path,
            ],
            check=True,
        )
        subprocess.run(
            [
                "weasyprint",
                "-s", CSS_PATH,
                html_path,
                pdf_path,
            ],
            check=True,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    check_tools()
    md_path = sys.argv[1]
    pdf_path = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(md_path)[0] + ".pdf"
    convert(md_path, pdf_path)
    print(pdf_path)


if __name__ == "__main__":
    main()
