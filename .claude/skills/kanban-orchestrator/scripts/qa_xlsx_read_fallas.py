#!/usr/bin/env python3
"""Lee la Hoja "Pruebas" de un Excel QA Consultor (ver qa_md_to_xlsx.py) y emite a stdout,
en JSON, las filas cuyo Resultado sea Falla/Error (case-insensitive). Usado en "Pruebas
Erróneas" para generar los hilos `### ERROR-QA #<n>` sin gate `Corregir`. Nunca
escribe en el archivo.

Uso: qa_xlsx_read_fallas.py <QA_Consultor.xlsx>

Requiere `openpyxl`. Si el host no lo tiene instalado, se re-ejecuta este mismo script dentro
de un contenedor Python descartable con `openpyxl` instalado al vuelo (requiere `docker` en
PATH) — mismo patrón que qa_md_to_xlsx.py, ver ahí el detalle.
"""
import json
import os
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FALLA_VALUES = {"falla", "error"}


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _has_openpyxl():
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def _read_fallas_native(xlsx_path):
    sys.path.insert(0, SCRIPT_DIR)
    from qa_xlsx_schema import SHEET2_NAME
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, data_only=True)
    if SHEET2_NAME not in wb.sheetnames:
        die(f"{xlsx_path} no tiene una hoja '{SHEET2_NAME}' — ¿es un QA Consultor válido?")
    ws = wb[SHEET2_NAME]

    header_row = None
    col_by_name = {}
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 20)):
        values = {c.value: c.column for c in row if c.value is not None}
        if any(str(v).strip().lower() == "resultado" for v in values):
            header_row = row[0].row
            for cell in row:
                if cell.value is not None:
                    col_by_name[str(cell.value).strip()] = cell.column
            break
    if header_row is None:
        die(f"{xlsx_path}: no se encontró la fila de encabezados (columna 'Resultado') en '{SHEET2_NAME}'")

    def col(name):
        return col_by_name.get(name)

    rows = []
    for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row):
        numero_cell = row[col("#") - 1] if col("#") else None
        if numero_cell is None or numero_cell.value in (None, ""):
            continue
        resultado_cell = row[col("Resultado") - 1] if col("Resultado") else None
        resultado = str(resultado_cell.value).strip() if resultado_cell and resultado_cell.value else ""
        if resultado.strip().lower() not in FALLA_VALUES:
            continue

        def val(name):
            c = col(name)
            if not c:
                return None
            cell = row[c - 1]
            return cell.value if cell.value not in (None, "") else None

        rows.append({
            "numero": int(numero_cell.value),
            "prueba": val("Prueba"),
            "ruta": val("Ruta del menú"),
            "resultado": resultado,
            "comentarios": val("Comentarios / Evidencia"),
            "fecha_ejecucion": str(val("Fecha de ejecución")) if val("Fecha de ejecución") else None,
            "ejecutado_por": val("Ejecutado por"),
        })
    return rows


def _run_in_docker(xlsx_path):
    if shutil.which("docker") is None:
        die(
            "Falta openpyxl (no instalado en este host) y tampoco hay `docker` en PATH para "
            "correrlo en contenedor. Instalar con: "
            "sudo apt-get install -y python3-openpyxl"
        )
    xlsx_dir = os.path.dirname(os.path.abspath(xlsx_path)) or "."
    xlsx_name = os.path.basename(xlsx_path)
    result = subprocess.run(
        [
            "docker", "run", "--rm",
            "-v", f"{SCRIPT_DIR}:/scripts:ro",
            "-v", f"{xlsx_dir}:/data:ro",
            "python:3.12-slim", "sh", "-c",
            "pip install -q openpyxl >/dev/null 2>&1 && "
            f"python3 /scripts/{os.path.basename(__file__)} /data/{xlsx_name}",
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        die(f"lectura en contenedor falló:\n{result.stderr or result.stdout}")
    return json.loads(result.stdout)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    xlsx_path = sys.argv[1]
    if not os.path.exists(xlsx_path):
        die(f"no existe {xlsx_path}")

    if _has_openpyxl():
        rows = _read_fallas_native(xlsx_path)
        print(json.dumps(rows, ensure_ascii=False))
    else:
        print(json.dumps(_run_in_docker(xlsx_path), ensure_ascii=False))


if __name__ == "__main__":
    main()
