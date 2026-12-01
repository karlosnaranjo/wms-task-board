#!/usr/bin/env python3
"""Contrato de estado de una cola (esquema 1) que Factory valida en su endpoint de estado.

Modulo unico del contrato (el de Enpiso es una copia con otro bloque PROJECT/STAGES): estado de cola, etapas,
resultado (`outcome`) y notas por etapa y por tarjeta, y `summary` de la corrida.
`build_status` es una funcion pura (no lee archivos ni reloj); `write_status` lo escribe de forma atomica.
"""
import json
import os

SCHEMA = 1
# Unico bloque que difiere entre repos: proyecto y etapas del ejecutor, en orden de ejecucion
PROJECT = "wms"
STAGES = ("develop",)
STAGE = STAGES[0]
# Estado de etapa
STAGE_STATES = ("pending", "running", "done", "skipped")
# Resultado de una etapa o de una tarjeta en una etapa
OUTCOMES = ("ok", "con_avisos", "bloqueada", "fallida", "omitida")
# Resultado global de la corrida (summary.result); None mientras no termina
RUN_RESULTS = ("ok", "con_avisos", "incompleta")
NOTES_MAX = 200
# Gravedad ascendente; `omitida` no entra
_SEVERITY = ("ok", "con_avisos", "bloqueada", "fallida")
QUEUE_STATES = ("queued", "running", "paused", "done", "failed", "cancelled")

# status de .state.json -> status de tarjeta del esquema
_CARD_STATUS = {"pending": "queued", "running": "running", "done": "done", "failed": "failed", "blocked": "blocked"}
# status de la tarjeta -> outcome por defecto de la etapa `develop`
_CARD_OUTCOME = {"done": "ok", "failed": "fallida", "blocked": "bloqueada"}
# estado de la cola -> status de la etapa en curso
_STAGE_STATUS = {"queued": "pending", "running": "running", "paused": "running", "done": "done",
                 "failed": "done", "cancelled": "skipped"}


def _result(status, note):
    """`OK|FALLÓ|BLOQUEADA|None` a partir del status y la nota de la tarjeta."""
    if status == "failed":
        return "FALLÓ"
    if status == "blocked" or "BLOQUEADA" in (note or "").upper():
        return "BLOQUEADA"
    if status == "done" and "RESULTADO: OK" in (note or "").upper():
        return "OK"
    return None


def worst(outcomes):
    """Outcome mas grave (fallida > bloqueada > con_avisos > ok); `omitida`/invalidos no cuentan; vacio -> None."""
    best = -1
    for o in outcomes or []:
        if o in _SEVERITY:
            best = max(best, _SEVERITY.index(o))
    return _SEVERITY[best] if best >= 0 else None


def _outcome(value):
    return value if isinstance(value, str) and value in OUTCOMES else None


def _notes(value):
    if value is None:
        return ""
    try:
        return (value if isinstance(value, str) else str(value))[:NOTES_MAX]
    except Exception:
        return ""


def _pair(raw):
    """`{outcome, notes}` saneado a partir de un valor cualquiera (nunca lanza)."""
    raw = raw if isinstance(raw, dict) else {}
    return {"outcome": _outcome(raw.get("outcome")), "notes": _notes(raw.get("notes"))}


def _get(d, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def stage_outcome(status, name):
    """Outcome de la etapa `name` en un status ya armado (o viejo, sin `outcome`); None si no hay. No lanza."""
    try:
        for s in status.get("stages") or []:
            if isinstance(s, dict) and s.get("name") == name:
                return _outcome(s.get("outcome"))
    except Exception:
        pass
    return None


def card_outcome(status, key, name):
    """Outcome de la tarjeta `key` en la etapa `name` en un status ya armado; None si no hay. No lanza."""
    try:
        for c in status.get("cards") or []:
            if isinstance(c, dict) and str(c.get("key")) == str(key):
                return _outcome(_get(c, "stages", name, "outcome"))
    except Exception:
        pass
    return None


def _card(card, entry):
    key = str(card.get("key"))
    entry = entry or {}
    status = _CARD_STATUS.get(entry.get("status", "pending"), "queued")
    note = entry.get("note") or ""
    return {
        "key": key,
        "id": card.get("id"),
        "title": card.get("title") or "",
        "status": status,
        "attempts": entry.get("attempts") or 0,
        "started": entry.get("started"),
        "seconds": entry.get("seconds"),
        "result": _result(status, note),
        "note": note,
        "after": [str(a) for a in card.get("after") or []],
        "repos": list(card.get("repos") or []),
        "account": card.get("account"),
    }


def _stages(run_state, stage, stage_status):
    """Lista `[(name, status)]` de las etapas.

    Si `stage_status` ({etapa: pending|running|done|skipped}) la trae, se respeta (valor invalido o
    ausente -> pending). Si no, se deriva: etapas anteriores a `stage` = done, `stage` segun el estado
    de la cola y las posteriores pending (skipped si la cola fue cancelada).
    """
    if stage_status:
        return [(n, stage_status.get(n) if stage_status.get(n) in STAGE_STATES else "pending") for n in STAGES]
    cur = STAGES.index(stage)
    after = "skipped" if run_state == "cancelled" else "pending"
    return [(n, "done" if k < cur else _STAGE_STATUS[run_state] if k == cur else after)
            for k, n in enumerate(STAGES)]


def build_status(queue_name, cards, state, run_state, pid, usage, now, stage=None, stage_status=None, outcomes=None):
    """Arma el reporte (esquema 1) sin leer archivos.

    cards: lista de dicts de la cola (`key`, `id`, `title`, `after`, `repos`, `account`).
    state: contenido de `.state.json` ({clave: {status, attempts, started, seconds, note}}); puede faltar.
    run_state: estado de la cola (str de QUEUE_STATES) o dict {"state": ..., "reason": "quota"} si esta pausada por cuota.
    usage: dict {account, five_hour, seven_day, resets_at} o None.
    now: datetime; si es naive se interpreta en hora local.
    stage: etapa en curso (una de STAGES; por omision o si es invalida, STAGE).
    stage_status: dict opcional {etapa: pending|running|done|skipped} que fija el estado de cada etapa.
    outcomes: dict opcional {"stages": {etapa: {outcome, notes}}, "cards": {key: {etapa: {outcome, notes}}}}
      armado por el ejecutor; un outcome fuera de OUTCOMES se vuelve None y las notas se recortan a NOTES_MAX.
    """
    state = state or {}
    reason = None
    if isinstance(run_state, dict):
        reason = run_state.get("reason")
        run_state = run_state.get("state")
    run_state = run_state if run_state in QUEUE_STATES else "queued"
    stage = stage if stage in STAGES else STAGE
    out_cards = [_card(c, state.get(str(c.get("key")))) for c in cards or []]
    stage_list = _stages(run_state, stage, stage_status)
    stage_names = [n for n, _ in stage_list]
    try:
        stage_data = {n: _pair(_get(outcomes, "stages", n)) for n in stage_names}
        for c in out_cards:
            c["stages"] = {n: _pair(_get(outcomes, "cards", c["key"], n)) for n in stage_names}
    except Exception:
        stage_data = {n: _pair(None) for n in stage_names}
        for c in out_cards:
            c["stages"] = {n: _pair(None) for n in stage_names}
    for c in out_cards:
        dev = c["stages"].get("develop")
        if dev is not None and dev["outcome"] is None:
            dev["outcome"] = _CARD_OUTCOME.get(c["status"])

    out_stages = []
    for n, st in stage_list:
        data = stage_data[n]
        outcome = data["outcome"] if st in ("done", "skipped") else None
        if outcome is None and st == "done" and n == "develop":
            outcome = worst(c["stages"]["develop"]["outcome"] for c in out_cards) if out_cards else "omitida"
        elif outcome is None and st == "skipped":
            outcome = "omitida"
        out_stages.append({"name": n, "status": st, "outcome": outcome, "notes": data["notes"]})

    attention = []
    for c in out_cards:
        if c["status"] in ("blocked", "failed"):
            attention.append({"kind": c["status"], "card": c["key"], "msg": c["note"] or c["title"]})
    if run_state == "paused":
        attention.append({"kind": "quota" if reason == "quota" else "paused", "card": None,
                          "msg": "cola pausada por cuota" if reason == "quota" else "cola pausada"})

    if usage is not None:
        usage = {k: usage.get(k) for k in ("account", "five_hour", "seven_day", "resets_at")}
    return {
        "schema": SCHEMA,
        "queue": queue_name,
        "project": PROJECT,
        "pid": pid,
        "heartbeat": (now if now.tzinfo else now.astimezone()).isoformat(timespec="seconds"),
        "state": run_state,
        "stage": stage,
        "stages": out_stages,
        "cards": out_cards,
        "usage": usage,
        "attention": attention,
        "summary": _summary(run_state, out_stages, out_cards),
    }


def _summary(run_state, out_stages, out_cards):
    """`{cards_total, cards_complete, result}`.

    Tarjeta completa = outcome ok/con_avisos en TODAS las etapas no `skipped`. `result`: None mientras la cola
    no termina; `incompleta` si fue cancelada, fallo, hay tarjetas incompletas o una etapa quedo bloqueada/fallida; si no, `ok` o `con_avisos`.
    """
    active = [s["name"] for s in out_stages if s["status"] != "skipped"]
    complete = [c for c in out_cards
                if all(c["stages"].get(n, {}).get("outcome") in ("ok", "con_avisos") for n in active)]
    if run_state in ("queued", "running", "paused"):
        result = None
    elif (run_state in ("cancelled", "failed") or len(complete) < len(out_cards)
          or any(s["outcome"] in ("bloqueada", "fallida") for s in out_stages)):
        result = "incompleta"
    else:
        every = [s["outcome"] for s in out_stages] + [c["stages"][n]["outcome"] for c in out_cards for n in active]
        result = "ok" if worst(every) in (None, "ok") else "con_avisos"
    return {"cards_total": len(out_cards), "cards_complete": len(complete), "result": result}


def write_status(path, status):
    """Escritura atomica: `<path>.<pid>.tmp` + os.replace. Devuelve True si escribio."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(status, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
