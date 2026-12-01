"""Deducción del código de bloqueo de una tarjeta de cola (módulo puro, solo biblioteca estándar).

Si el ejecutor no manda `block.code`, se deduce del `note` o `result` de la tarjeta.
Frases reconocidas: docs/contrato-bloqueo-cola.md, sección 5.
"""
import unicodedata

DETAIL_MAX = 300
BLOCKED_STATES = ("blocked", "failed")


def _norm(text):
    text = unicodedata.normalize("NFD", str(text or "").lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def deduce_code(text):
    t = _norm(text)
    if "size_gate" in t or "supera el size" in t or "umbral" in t:
        return "size_gate"
    if "falta informacion" in t or "incompleto" in t:
        return "missing_info"
    if ("depende de" in t or "rama" in t) and ("publicad" in t or "fusionad" in t):
        return "depends_on_branch"
    if "cuota" in t or (("hit your" in t or "limit" in t) and "resets" in t):
        return "quota"
    if "bucle de pruebas" in t:
        return "test_loop"
    if "atasco" in t or "sin avance" in t:
        return "stalled"
    return "unknown"


def _valid_block(block):
    return isinstance(block, dict) and isinstance(block.get("code"), str) and block["code"].strip() != ""


def enrich_card(card):
    """Copia de la tarjeta con `block` si está blocked/failed y no trae uno válido; si no, la misma tarjeta."""
    if not isinstance(card, dict) or card.get("status") not in BLOCKED_STATES or _valid_block(card.get("block")):
        return card
    detail = card.get("note") or card.get("result") or ""
    detail = detail if isinstance(detail, str) else str(detail)
    return dict(card, block={"code": deduce_code(detail), "detail": detail[:DETAIL_MAX]})


def enrich_cards(status):
    """Copia del status con las tarjetas enriquecidas; sin `cards` lista devuelve el status tal cual."""
    cards = status.get("cards") if isinstance(status, dict) else None
    if not isinstance(cards, list):
        return status
    return dict(status, cards=[enrich_card(c) for c in cards])
