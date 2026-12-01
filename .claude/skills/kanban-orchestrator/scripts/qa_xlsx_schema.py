#!/usr/bin/env python3
"""Esquema y parseo compartido del documento QA Consultor (.md → .xlsx).

Sin dependencias externas (solo stdlib) — lo importan tanto el orquestador del lado host
(`qa_md_to_xlsx.py`, `qa_xlsx_read_fallas.py`) como el worker que corre openpyxl, nativo o
dentro de un contenedor descartable (`_qa_xlsx_builder.py`).
"""
import re

SHEET1_NAME = "Resumen"
SHEET2_NAME = "Pruebas"
TABLE_NAME = "TablaPruebasQA"
HEADERS = ["#", "Prueba", "Ruta del menú", "Qué hacer", "Resultado esperado",
           "Resultado", "Comentarios / Evidencia", "Fecha de ejecución", "Ejecutado por"]
RESULT_OPTIONS = ["OK", "Falla", "N/A"]
# Filas extra sin prueba, para que el consultor pueda agregar casos propios.
EXTRA_BLANK_ROWS = 50

TITLE_RE = re.compile(r"^#\s+(.+?)\s*\n")
CLIENTE_RE = re.compile(r"^\*\*Cliente:\*\*[ \t]*(.*)$", re.MULTILINE)
SOLICITADO_POR_RE = re.compile(r"^\*\*Solicitado por:\*\*[ \t]*(.*)$", re.MULTILINE)
ENTORNO_RE = re.compile(r"^\*\*Entorno de pruebas:\*\*[ \t]*(.*)$", re.MULTILINE)
FECHA_INICIO_RE = re.compile(r"^\*\*Fecha de inicio de pruebas:\*\*[ \t]*(.*)$", re.MULTILINE)
_BLANK_PLACEHOLDERS = {"", "—", "-", "n/a", "sin definir"}
INTRO_RE = re.compile(r"^##\s+Qué cambia y por qué\s*\n(.*?)(?=^##\s)", re.MULTILINE | re.DOTALL)
TEST_RE = re.compile(
    r"^###\s+Prueba\s+(\d+)\s*[—-]\s*(.+?)\s*\n"
    r"-\s*\*\*Ruta del menú:\*\*\s*(.*?)\n"
    r"-\s*\*\*Qué hacer:\*\*\s*(.*?)\n"
    r"-\s*\*\*Resultado esperado:\*\*\s*(.*?)"
    r"(?=\n###\s+Prueba\s+\d+|\n##\s|\Z)",
    re.MULTILINE | re.DOTALL,
)


def _clean_inline(text):
    """Colapsa el wrap de línea del markdown fuente a texto de una sola celda y quita
    marcado (**negrita**) que Excel no interpreta."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\n[ \t]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("**", "")


def clean_intro_text(text):
    """Igual que _clean_inline pero preservando separación de párrafos (línea en blanco)."""
    text = text.replace("\r\n", "\n").strip("\n")
    paragraphs = re.split(r"\n[ \t]*\n", text)
    cleaned = []
    for p in paragraphs:
        p = re.sub(r"\n[ \t]+", " ", p)
        p = re.sub(r"[ \t]+", " ", p).strip()
        p = p.replace("**", "")
        if p:
            cleaned.append(p)
    return "\n\n".join(cleaned)


def _extract_meta_field(md_text, regex):
    m = regex.search(md_text)
    if not m:
        return ""
    val = m.group(1).strip()
    return "" if val.lower() in _BLANK_PLACEHOLDERS else val


def parse_qa_consultor_md(md_text):
    """{"title", "cliente", "solicitado_por", "entorno_de_pruebas",
    "fecha_inicio_pruebas", "intro_raw", "tests": [{"numero","prueba","ruta","que_hacer",
    "resultado_esperado"}]}. Los 4 campos de metadata (`**Cliente:**`, etc., ver
    `qa/_templates/QA_CONSULTOR.md`) son opcionales — si el `.md` no los trae (documentos
    anteriores a la convención de metadatos, o tarjeta sin esa info), quedan en "" y el
    Excel los deja con la etiqueta puesta pero el valor vacío para que se completen a mano.
    `intro_raw` conserva los bloques ```mermaid``` sin tocar (los extrae/renderiza el
    llamador antes de limpiar el texto con clean_intro_text). Lanza ValueError con mensaje
    claro si el documento no sigue el formato exacto de `qa/_templates/QA_CONSULTOR.md` —
    nunca adivina una estructura distinta."""
    m = TITLE_RE.search(md_text)
    if not m:
        raise ValueError("no se encontró el título ('# <título>') al inicio del documento")
    title = m.group(1).strip()

    cliente = _extract_meta_field(md_text, CLIENTE_RE)
    solicitado_por = _extract_meta_field(md_text, SOLICITADO_POR_RE)
    entorno_de_pruebas = _extract_meta_field(md_text, ENTORNO_RE)
    fecha_inicio_pruebas = _extract_meta_field(md_text, FECHA_INICIO_RE)

    m = INTRO_RE.search(md_text)
    if not m:
        raise ValueError("no se encontró la sección '## Qué cambia y por qué'")
    intro_raw = m.group(1)

    tests = []
    for match in TEST_RE.finditer(md_text):
        numero, nombre, ruta, que_hacer, resultado = match.groups()
        tests.append({
            "numero": int(numero),
            "prueba": nombre.strip(),
            "ruta": _clean_inline(ruta),
            "que_hacer": _clean_inline(que_hacer),
            "resultado_esperado": _clean_inline(resultado),
        })
    if not tests:
        raise ValueError(
            "no se encontró ninguna prueba con el formato '### Prueba N — <nombre>' "
            "del template QA_CONSULTOR.md"
        )
    return {
        "title": title,
        "cliente": cliente,
        "solicitado_por": solicitado_por,
        "entorno_de_pruebas": entorno_de_pruebas,
        "fecha_inicio_pruebas": fecha_inicio_pruebas,
        "intro_raw": intro_raw,
        "tests": tests,
    }
