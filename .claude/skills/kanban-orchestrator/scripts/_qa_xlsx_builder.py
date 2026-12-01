#!/usr/bin/env python3
"""Worker que arma el .xlsx de QA Consultor a partir de un manifest.json ya preparado por
`qa_md_to_xlsx.py` (parseo del .md + diagramas Mermaid ya renderizados a PNG en el mismo
directorio que el manifest).

Solo depende de `openpyxl`/`Pillow` (más `qa_xlsx_schema.py`, mismo directorio) — sin
`subprocess` a herramientas externas — para poder correr tanto nativo (si el host tiene esas
librerías) como dentro de un contenedor Python descartable (ver `qa_md_to_xlsx.py`).

Paleta y logotipo: **placeholder neutro** (ver constantes DARK/ACCENT/ACCENT_BG/MUTED/
ACCENT_TINT abajo) — este es un port genérico, sin la identidad visual de ningún proyecto
real. Reemplaza esos valores hex por la paleta de marca real de este proyecto, y coloca un
logotipo propio en `assets/logo.png` (transparente, ancho > alto recomendado) si quieres que
aparezca en el banner — el código ya maneja con gracia que ese archivo no exista.

Uso: _qa_xlsx_builder.py <manifest.json> <salida.xlsx>
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_xlsx_schema import SHEET1_NAME, SHEET2_NAME, TABLE_NAME, HEADERS, RESULT_OPTIONS, \
    EXTRA_BLANK_ROWS

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(SCRIPT_DIR, "assets", "logo.png")

# Paleta placeholder neutra — REEMPLAZAR por la paleta de marca real de este proyecto.
DARK = "1F2933"        # fondo principal
ACCENT = "3B82F6"      # acento / títulos clave / cifras
ACCENT_BG = "E5EAF0"   # fondos secundarios suaves / tarjetas
MUTED = "6B7280"       # texto secundario
ACCENT_TINT = "DBEAFE"  # tinte muy claro del acento, para la fila "OK" de la tabla

FONT_NAME = "Arial"
BASE_SIZE = 11


def _font(**kwargs):
    """Font() con Arial 11 por defecto — se aplica explícito en cada celda (incluidas las
    filas en blanco de la tabla) porque el estilo "Normal" del workbook no se respeta de
    forma confiable en Excel/openpyxl para celdas sin fuente propia."""
    kwargs.setdefault("name", FONT_NAME)
    kwargs.setdefault("size", BASE_SIZE)
    return Font(**kwargs)

# Bloque de metadatos (banner + Cambio evaluado/Cliente/Entorno de pruebas/Solicitado
# por/Fecha de inicio de pruebas), igual en las dos hojas — ver write_header().
HEADER_BANNER_ROW = 1
META_START_ROW = 3
META_FIELDS = [
    ("Cambio evaluado:", "title"),
    ("Cliente:", "cliente"),
    ("Entorno de pruebas:", "entorno_de_pruebas"),
    ("Solicitado por:", "solicitado_por"),
    ("Fecha de inicio de pruebas:", "fecha_inicio_pruebas"),
]
META_END_ROW = META_START_ROW + len(META_FIELDS) - 1  # última fila de metadata (7)

SUMMARY_LABEL_ROW = META_END_ROW + 2   # 9
SUMMARY_VALUE_ROW = SUMMARY_LABEL_ROW + 1  # 10
TABLE_HEADER_ROW = SUMMARY_VALUE_ROW + 2   # 12 — fila 1 de la Excel Table
DATA_START_ROW = TABLE_HEADER_ROW + 1      # 13


def _die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def _fill_range(ws, row_start, row_end, col_start, col_end, color):
    fill = PatternFill("solid", fgColor=color)
    for r in range(row_start, row_end + 1):
        for c in range(col_start, col_end + 1):
            ws.cell(row=r, column=c).fill = fill


def write_header(ws, manifest, last_col_letter):
    """Banner con logotipo (opcional) + bloque de metadatos (Cambio evaluado/Cliente/Entorno
    de pruebas/Solicitado por/Fecha de inicio de pruebas), idéntico en las dos hojas. Los
    campos sin valor (el `.md` no los traía, o no aplica — ej. tarjeta manual sin
    requerimiento asociado) quedan con la etiqueta puesta y el valor vacío, listos para
    completarse a mano."""
    last_col = ord(last_col_letter) - ord("A") + 1

    # Banner: fondo principal + logotipo (si existe) + título del documento en el acento,
    # sobre oscuro.
    ws.merge_cells(f"A{HEADER_BANNER_ROW}:{last_col_letter}{HEADER_BANNER_ROW}")
    _fill_range(ws, HEADER_BANNER_ROW, HEADER_BANNER_ROW, 1, last_col, DARK)
    banner = ws.cell(row=HEADER_BANNER_ROW, column=1, value="Guía de Pruebas de Consultor")
    banner.font = _font(bold=True, size=13, color=ACCENT)
    banner.alignment = Alignment(vertical="center", horizontal="right", indent=2)
    ws.row_dimensions[HEADER_BANNER_ROW].height = 30
    if os.path.exists(LOGO_PATH):
        logo = XLImage(LOGO_PATH)
        logo_h = 22
        logo.width = int(logo.width * (logo_h / logo.height))
        logo.height = logo_h
        ws.add_image(logo, f"A{HEADER_BANNER_ROW}")

    # Tarjeta de metadatos: fondo secundario suave, con "Cambio evaluado" resaltado como
    # chip oscuro+acento (título clave — mismo tratamiento que las cifras).
    _fill_range(ws, META_START_ROW, META_END_ROW, 1, last_col, ACCENT_BG)
    for i, (label, key) in enumerate(META_FIELDS):
        r = META_START_ROW + i
        label_cell = ws.cell(row=r, column=1, value=label)
        label_cell.font = _font(bold=True, color=DARK)
        ws.merge_cells(f"B{r}:{last_col_letter}{r}")
        value_cell = ws.cell(row=r, column=2, value=manifest.get(key) or "")
        if key == "title":
            _fill_range(ws, r, r, 2, last_col, DARK)
            value_cell.font = _font(bold=True, color=ACCENT, size=12)
            value_cell.alignment = Alignment(wrap_text=True, vertical="center", indent=1)
            ws.row_dimensions[r].height = 18 * max(1, math.ceil(len(manifest.get(key) or "") / 190))
        else:
            value_cell.font = _font(color=MUTED)
            value_cell.alignment = Alignment(wrap_text=True, vertical="center", indent=1)


def build_sheet1(ws, manifest, data_dir):
    ws.column_dimensions["A"].width = 24
    for col in "BCDEFGH":
        ws.column_dimensions[col].width = 13
    last_col_letter = "H"

    write_header(ws, manifest, last_col_letter)

    row = META_END_ROW + 2
    subtitle_cell = ws.cell(row=row, column=1, value="Qué cambia y por qué")
    subtitle_cell.font = _font(bold=True, size=12, color=DARK)
    ws.merge_cells(f"A{row}:{last_col_letter}{row}")
    row += 1

    for paragraph in manifest["intro_text"].split("\n\n"):
        if not paragraph.strip():
            continue
        ws.merge_cells(f"A{row}:{last_col_letter}{row}")
        cell = ws.cell(row=row, column=1, value=paragraph)
        cell.font = _font()
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        lines_estimate = max(1, math.ceil(len(paragraph) / 100))
        ws.row_dimensions[row].height = 15 * lines_estimate
        row += 1

    row += 1
    max_width_px = 650
    for png_name in manifest["diagram_pngs"]:
        img = XLImage(os.path.join(data_dir, png_name))
        if img.width > max_width_px:
            scale = max_width_px / img.width
            img.width = max_width_px
            img.height = int(img.height * scale)
        ws.add_image(img, f"A{row}")
        row += max(2, math.ceil(img.height / 20)) + 1


def build_sheet2(ws, manifest):
    tests = manifest["tests"]
    total_rows = len(tests) + EXTRA_BLANK_ROWS
    last_row = TABLE_HEADER_ROW + total_rows
    last_col_letter = get_column_letter(len(HEADERS))
    last_col = len(HEADERS)

    write_header(ws, manifest, last_col_letter)

    # Franja de cifras: fondo principal + números en el acento (mismo tratamiento que
    # "Cambio evaluado" en la tarjeta de metadatos — el acento es para títulos clave Y cifras).
    _fill_range(ws, SUMMARY_LABEL_ROW, SUMMARY_VALUE_ROW, 1, last_col, DARK)
    summary_labels = ["Total pruebas", "OK", "Falla", "N/A", "Pendiente"]
    for i, label in enumerate(summary_labels):
        cell = ws.cell(row=SUMMARY_LABEL_ROW, column=i + 1, value=label)
        cell.font = _font(bold=True, color=ACCENT_BG, size=10)
        cell.alignment = Alignment(horizontal="center")

    data_range_num = f"A{DATA_START_ROW}:A{last_row}"
    data_range_res = f"F{DATA_START_ROW}:F{last_row}"
    summary_formulas = [
        f"=COUNTA({data_range_num})",
        f'=COUNTIF({data_range_res},"OK")',
        f'=COUNTIF({data_range_res},"Falla")',
        f'=COUNTIF({data_range_res},"N/A")',
        f"=A{SUMMARY_VALUE_ROW}-B{SUMMARY_VALUE_ROW}-C{SUMMARY_VALUE_ROW}-D{SUMMARY_VALUE_ROW}",
    ]
    for i, formula in enumerate(summary_formulas):
        cell = ws.cell(row=SUMMARY_VALUE_ROW, column=i + 1, value=formula)
        cell.font = _font(bold=True, color=ACCENT, size=16)
        cell.alignment = Alignment(horizontal="center")

    for i, header in enumerate(HEADERS):
        cell = ws.cell(row=TABLE_HEADER_ROW, column=i + 1, value=header)
        cell.font = _font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=DARK)

    for offset, test in enumerate(tests):
        r = DATA_START_ROW + offset
        ws.cell(row=r, column=1, value=test["numero"])
        ws.cell(row=r, column=2, value=test["prueba"])
        ws.cell(row=r, column=3, value=test["ruta"])
        ws.cell(row=r, column=4, value=test["que_hacer"])
        ws.cell(row=r, column=5, value=test["resultado_esperado"])

    widths = [4, 28, 22, 38, 38, 12, 38, 16, 16]
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    for r in range(DATA_START_ROW, last_row + 1):
        for c in range(1, len(HEADERS) + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = _font()
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    table_ref = f"A{TABLE_HEADER_ROW}:{last_col_letter}{last_row}"
    tbl = Table(displayName=TABLE_NAME, ref=table_ref)
    tbl.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showFirstColumn=False,
                                         showLastColumn=False, showRowStripes=True,
                                         showColumnStripes=False)
    ws.add_table(tbl)

    dv = DataValidation(type="list", formula1='"' + ",".join(RESULT_OPTIONS) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(data_range_res)

    red = PatternFill("solid", fgColor="FFC7CE")
    green = PatternFill("solid", fgColor=ACCENT_TINT)
    yellow = PatternFill("solid", fgColor="FFEB9C")
    ws.conditional_formatting.add(data_range_res, CellIsRule(operator="equal", formula=['"Falla"'], fill=red))
    ws.conditional_formatting.add(data_range_res, CellIsRule(operator="equal", formula=['"Error"'], fill=red))
    ws.conditional_formatting.add(data_range_res, CellIsRule(operator="equal", formula=['"OK"'], fill=green))
    ws.conditional_formatting.add(data_range_res, CellIsRule(operator="equal", formula=['"N/A"'], fill=yellow))

    ws.freeze_panes = f"A{DATA_START_ROW}"


def build(manifest, data_dir, out_path):
    wb = Workbook()
    ws1 = wb.active
    ws1.title = SHEET1_NAME
    build_sheet1(ws1, manifest, data_dir)

    ws2 = wb.create_sheet(SHEET2_NAME)
    build_sheet2(ws2, manifest)

    wb.save(out_path)


def main():
    if len(sys.argv) < 3:
        _die("uso: _qa_xlsx_builder.py <manifest.json> <salida.xlsx>")
    manifest_path, out_path = sys.argv[1], sys.argv[2]
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    build(manifest, os.path.dirname(os.path.abspath(manifest_path)), out_path)


if __name__ == "__main__":
    main()
