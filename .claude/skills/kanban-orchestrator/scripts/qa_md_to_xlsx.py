#!/usr/bin/env python3
"""Convierte el .md de QA Consultor (`qa/<slug>/QA_CONSULTOR.md`, mismo formato que
`qa/_templates/QA_CONSULTOR.md`) a un Excel editable de 2 hojas: "Resumen" (intro "Qué cambia
y por qué" + diagramas Mermaid como imagen) y "Pruebas" (tabla con dropdown OK/Falla/N/A en
Resultado, fila-resumen de conteos). Reemplaza a plan_to_pdf.py para este documento por
defecto en este proyecto (`qa_docs.flags.qa_consultor_format="excel"`).

Uso: qa_md_to_xlsx.py <QA_CONSULTOR.md> [salida.xlsx]

Los bloques ```mermaid se renderizan con `mmdc` igual que en plan_to_pdf.py (mismos
requisitos: `@mermaid-js/mermaid-cli` + Chromium local, ver mermaid_render.py).

El armado del .xlsx en sí requiere `openpyxl` + `Pillow`. Si el host no las tiene instaladas
(caso normal: no hay pip a nivel sistema), se corren dentro de un contenedor Python
descartable (`python:3.12-slim`, `pip install -q openpyxl Pillow` al vuelo). Requiere
`docker` en PATH en ese caso. No instala nada de forma permanente en ningún lado.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_xlsx_schema import parse_qa_consultor_md, clean_intro_text
from mermaid_render import die, extract_and_render_mermaid

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _has_openpyxl():
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def build_xlsx(manifest_path, out_path):
    builder = os.path.join(SCRIPT_DIR, "_qa_xlsx_builder.py")
    if _has_openpyxl():
        subprocess.run([sys.executable, builder, manifest_path, out_path], check=True)
        return

    if shutil.which("docker") is None:
        die(
            "Falta openpyxl (no instalado en este host) y tampoco hay `docker` en PATH para "
            "correrlo en contenedor. Instalar con: "
            "sudo apt-get install -y python3-openpyxl python3-pil"
        )
    data_dir = os.path.dirname(manifest_path)
    manifest_name = os.path.basename(manifest_path)
    result = subprocess.run(
        [
            "docker", "run", "--rm",
            "-v", f"{SCRIPT_DIR}:/scripts:ro",
            "-v", f"{data_dir}:/data",
            "python:3.12-slim", "sh", "-c",
            "pip install -q openpyxl Pillow && "
            f"python3 /scripts/_qa_xlsx_builder.py /data/{manifest_name} /data/output.xlsx",
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        die(f"la construcción del .xlsx en contenedor falló:\n{result.stderr or result.stdout}")
    container_out = os.path.join(data_dir, "output.xlsx")
    if not os.path.exists(container_out):
        die("el contenedor terminó sin generar output.xlsx")
    shutil.copy(container_out, out_path)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)

    md_path = sys.argv[1]
    if not os.path.exists(md_path):
        die(f"no existe {md_path}")
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(md_path)[0] + ".xlsx"

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    try:
        parsed = parse_qa_consultor_md(md_text)
    except ValueError as e:
        die(f"{md_path}: {e}")

    tmpdir = tempfile.mkdtemp(prefix="qa_md_to_xlsx_")
    try:
        intro_no_mermaid, png_paths = extract_and_render_mermaid(parsed["intro_raw"], tmpdir)
        manifest = {
            "title": parsed["title"],
            "cliente": parsed["cliente"],
            "solicitado_por": parsed["solicitado_por"],
            "entorno_de_pruebas": parsed["entorno_de_pruebas"],
            "fecha_inicio_pruebas": parsed["fecha_inicio_pruebas"],
            "intro_text": clean_intro_text(intro_no_mermaid),
            "diagram_pngs": [os.path.basename(p) for p in png_paths],
            "tests": parsed["tests"],
        }
        manifest_path = os.path.join(tmpdir, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False)
        build_xlsx(manifest_path, out_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print(out_path)


if __name__ == "__main__":
    main()
