#!/usr/bin/env python3
"""Almacén de tablero en archivos (solo stdlib, sin red).

Estructura bajo `<root>/board/` (o la carpeta que indique `board_files.dir`):
  board.json                       columnas, etiquetas y contadores de ids
  cards/<number>.md                cabecera `clave: valor` entre `---` + descripción
  cards/<number>.comments.json     lista de comentarios
  cards/<number>.checklists.json   lista de checklists
  cards/<number>.attachments.json  índice de adjuntos
  cards/<number>.attachments/      archivos adjuntos
"""
import json
import os
import re
import tempfile

BOARD_DIR = "board"
NUMBER_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
COUNTERS = {
    "card": "next_card_id",
    "comment": "next_comment_id",
    "attachment": "next_attachment_id",
    "checklist": "next_checklist_id",
}
FIELDS = ("id", "number", "title", "column", "tags", "assignees", "order",
          "archived", "created_at", "updated_at")


class BoardFilesError(Exception):
    pass


class Board(dict):
    """Dict del board.json que recuerda su raíz para que `next_id` pueda guardar."""
    root = None


def board_dir(root, dir_name=None):
    d = dir_name or BOARD_DIR
    return d if os.path.isabs(d) else os.path.join(root, d)


def cards_dir(root):
    return os.path.join(board_dir(root), "cards")


def validate_number(number):
    s = str(number)
    if not NUMBER_RE.match(s) or s in (".", ".."):
        raise BoardFilesError("número de tarjeta inválido: %r" % s)
    return s


def card_path(root, number, suffix=".md"):
    return os.path.join(cards_dir(root), validate_number(number) + suffix)


def atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_board(root):
    path = os.path.join(board_dir(root), "board.json")
    if not os.path.exists(path):
        raise BoardFilesError("no existe %s" % path)
    board = Board(load_json(path, {}))
    board.root = root
    for key in COUNTERS.values():
        board.setdefault(key, 1)
    board.setdefault("columns", [])
    board.setdefault("tags", [])
    return board


def save_board(root, board):
    save_json(os.path.join(board_dir(root), "board.json"), dict(board))


def next_id(board, kind):
    """Devuelve el siguiente id del tipo (card, comment, attachment, checklist), incrementa
    el contador y, si el board viene de `load_board`, lo guarda."""
    key = COUNTERS.get(kind)
    if key is None:
        raise BoardFilesError("tipo de id desconocido: %r" % kind)
    value = int(board.get(key, 1))
    board[key] = value + 1
    if board.root is not None:
        save_board(board.root, board)
    return value


def _split_list(value, cast=str):
    return [cast(p.strip()) for p in value.split(",") if p.strip()]


def parse_card(text):
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        raise BoardFilesError("la tarjeta debe empezar con '---'")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise BoardFilesError("falta el '---' de cierre de la cabecera")
    card = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(": ")
        if not sep:
            key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or not key:
            raise BoardFilesError("línea de cabecera inválida: %r" % line)
        card[key] = value
    try:
        card["id"] = int(card["id"]) if card.get("id", "") != "" else None
        card["order"] = int(card.get("order") or 0)
    except ValueError:
        raise BoardFilesError("id u order no numérico")
    card["tags"] = _split_list(card.get("tags", ""))
    try:
        card["assignees"] = _split_list(card.get("assignees", ""), int)
    except ValueError:
        raise BoardFilesError("assignees no numérico")
    card["archived"] = card.get("archived", "false").strip().lower() == "true"
    card["description"] = "\n".join(lines[end + 1:])
    return card


def render_card(card):
    out = ["---"]
    for key in FIELDS:
        v = card.get(key)
        if key in ("tags", "assignees"):
            v = ", ".join(str(x) for x in (v or []))
        elif key == "archived":
            v = "true" if v else "false"
        elif key == "order":
            v = int(v or 0)
        elif v is None:
            v = ""
        v = str(v)
        if "\n" in v or "\r" in v:
            raise BoardFilesError("el campo %s no puede tener saltos de línea" % key)
        if key in ("tags",) and any("," in t for t in (card.get(key) or [])):
            raise BoardFilesError("las etiquetas no pueden contener comas")
        out.append(("%s: %s" % (key, v)).rstrip(" ") if v == "" else "%s: %s" % (key, v))
    out.append("---")
    return "\n".join(out) + "\n" + (card.get("description") or "")


def write_card(root, card):
    number = validate_number(card.get("number", ""))
    atomic_write(card_path(root, number), render_card(card))


def list_cards(root):
    d = cards_dir(root)
    if not os.path.isdir(d):
        return []
    cards = []
    for name in os.listdir(d):
        if name.endswith(".md") and not name.startswith("."):
            with open(os.path.join(d, name), encoding="utf-8", newline="") as f:
                cards.append(parse_card(f.read()))
    cards.sort(key=lambda c: (c["order"], c["id"] if c["id"] is not None else 0))
    return cards


def read_card(root, number_or_id):
    """Lee por número (nombre de archivo) y, si no existe, por id numérico."""
    ref = validate_number(number_or_id)
    path = card_path(root, ref)
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            return parse_card(f.read())
    if ref.isdigit():
        for c in list_cards(root):
            if c["id"] == int(ref):
                return c
    raise BoardFilesError("tarjeta no encontrada: %s" % ref)
