"""Conector `files`: el tablero vive en archivos bajo `board_files.dir` (por omisión `board/`). Lectura y escritura."""
import json
import os
import shutil
import time

import board_files
from board_connector import BoardConnector, ConnectorError

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


def _out(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


class FilesConnector(BoardConnector):
    name = "files"

    def __init__(self, cfg=None):
        self.cfg = cfg or {}
        dir_name = (self.cfg.get("board_files") or {}).get("dir", "board")
        self.board_path = board_files.board_dir(REPO_ROOT, dir_name)
        self.cards_path = os.path.join(self.board_path, "cards")

    # ---- helpers ----
    def _board(self):
        path = os.path.join(self.board_path, "board.json")
        if not os.path.exists(path):
            raise ConnectorError("no existe el tablero de archivos: %s" % path)
        return board_files.load_json(path, {})

    def _cards(self):
        if not os.path.isdir(self.cards_path):
            return []
        cards = []
        for name in os.listdir(self.cards_path):
            if name.endswith(".md") and not name.startswith("."):
                with open(os.path.join(self.cards_path, name), encoding="utf-8", newline="") as f:
                    cards.append(board_files.parse_card(f.read()))
        cards.sort(key=lambda c: (c["order"], c["id"] if c["id"] is not None else 0))
        return cards

    def _find(self, ref):
        for c in self._cards():
            if str(c.get("id")) == str(ref) or str(c.get("number")) == str(ref):
                return c
        return None

    def _sidecar(self, number, suffix, default):
        return board_files.load_json(os.path.join(self.cards_path, board_files.validate_number(number) + suffix), default)

    @staticmethod
    def _col_by_key(board):
        return {c.get("key"): c for c in board.get("columns", [])}

    @staticmethod
    def _tag_id_by_name(board):
        return {t.get("name"): t.get("id") for t in board.get("tags", [])}

    # ---- lectura ----
    def _op_config(self, args):
        safe = json.loads(json.dumps(self.cfg))
        for section in safe.values():
            if isinstance(section, dict) and "token" in section:
                section["token"] = "***" + str(section["token"])[-4:]
        _out(safe)

    def _op_board(self, args):
        b = self._board()
        _out({"id": b.get("id"), "name": b.get("name"),
              "columns": {c["id"]: c["name"] for c in b.get("columns", [])}})

    def _op_tags(self, args):
        _out({t["id"]: t["name"] for t in self._board().get("tags", [])})

    def _op_cards(self, args):
        b = self._board()
        cols = self._col_by_key(b)
        ia_tag = (self.cfg.get("tags") or {}).get("ia")
        ccfg = self.cfg.get("columns") or {}
        excluded = {c for c in (ccfg.get("liberado"), ccfg.get("archivado")) if c}
        ids = self._tag_id_by_name(b)
        out = []
        for k in self._cards():
            col = cols.get(k.get("column")) or {}
            if k.get("archived") or col.get("id") in excluded:
                continue
            has_ia = ia_tag is not None and any(ids.get(t) == ia_tag for t in k["tags"])
            out.append({
                "id": k["id"], "number": k["number"], "title": k.get("title"),
                "column_id": col.get("id"), "column": col.get("name"),
                "tags": list(k["tags"]), "assignees": list(k["assignees"]),
                "managed": bool(has_ia), "origin": "tarjeta-IA" if has_ia else None,
                "requirement": None,
            })
        _out(out)

    def _op_card(self, args):
        k = self._find(args[0])
        if k is None:
            _out(None)
            return
        b = self._board()
        col = self._col_by_key(b).get(k.get("column")) or {}
        ids = self._tag_id_by_name(b)
        _out({
            "id": k["id"], "number": k["number"], "title": k.get("title"),
            "description": k.get("description"), "column_id": col.get("id"),
            "tags": [{"id": ids.get(t), "name": t} for t in k["tags"]],
            "assignees": [{"id": a, "name": str(a)} for a in k["assignees"]],
            "attachments": self._sidecar(k["number"], ".attachments.json", []),
            "archived_at": (k.get("updated_at") or None) if k.get("archived") else None,
        })

    def _op_card_comments(self, args):
        k = self._find(args[0])
        _out(self._sidecar(k["number"], ".comments.json", []) if k else [])

    def _attachments(self, cid):
        k = self._find(cid)
        if k is None:
            raise ConnectorError("no se encontró la tarjeta %s en el tablero." % cid)
        return k, self._sidecar(k["number"], ".attachments.json", [])

    def _op_attachments(self, args):
        _, items = self._attachments(args[0])
        _out([{f: a.get(f) for f in ("id", "title", "original_name", "file_name", "created_at")} for a in items])

    def _op_attach_download(self, args):
        attachment_id, out_path = args[0], args[1]
        for k in self._cards():
            for a in self._sidecar(k["number"], ".attachments.json", []):
                if str(a.get("id")) == str(attachment_id):
                    name = os.path.basename(a.get("file_name") or "")
                    src = os.path.join(self.cards_path, board_files.validate_number(k["number"]) + ".attachments", name)
                    if not name or not os.path.isfile(src):
                        raise ConnectorError("falta el archivo del adjunto %s" % attachment_id)
                    shutil.copyfile(src, out_path)
                    _out({"attachment_id": attachment_id, "saved_to": out_path, "bytes": os.path.getsize(out_path)})
                    return
        raise ConnectorError("no se encontró el adjunto %s" % attachment_id)

    def _op_requirement(self, args):
        raise ConnectorError("el modo archivos no tiene requerimientos")

    _op_comment_req = _op_requirement

    def _op_board_processes(self, args):
        _out([])

    def _op_card_times(self, args):
        _out({"card_id": args[0] if args else None, "times": [], "missing_codes": []})

    # ---- escritura ----
    _ITEM_FIELDS = ("title", "percent", "is_done", "start_date", "end_date",
                    "priority_id", "depends_on_item_id", "position", "assignee_ids")

    @staticmethod
    def _now():
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def _need(self, args, n, usage):
        if len(args) < n:
            raise ConnectorError("Uso: " + usage)

    def _card_or_fail(self, ref):
        k = self._find(ref)
        if k is None:
            raise ConnectorError("no se encontró la tarjeta %s en el tablero." % ref)
        return k

    def _save_card(self, k):
        k["updated_at"] = self._now()
        board_files.atomic_write(os.path.join(self.cards_path, board_files.validate_number(k["number"]) + ".md"),
                                 board_files.render_card(k))

    def _next_id(self, kind):
        b = self._board()
        key = board_files.COUNTERS[kind]
        value = int(b.get(key, 1))
        b[key] = value + 1
        board_files.save_json(os.path.join(self.board_path, "board.json"), b)
        return value

    def _save_sidecar(self, number, suffix, data):
        board_files.save_json(os.path.join(self.cards_path, board_files.validate_number(number) + suffix), data)

    def _brief(self, k):
        b = self._board()
        col = self._col_by_key(b).get(k.get("column")) or {}
        out = {"ok": True, "id": k["id"], "number": k["number"], "title": k.get("title"),
               "column_id": col.get("id"), "tags": list(k["tags"]), "assignees": list(k["assignees"])}
        if k.get("archived"):
            out["archived_at"] = k.get("updated_at") or None
        print(json.dumps(out, ensure_ascii=False))

    @staticmethod
    def _ints(text, what):
        try:
            return [int(x) for x in text.split(",") if x.strip()]
        except ValueError:
            raise ConnectorError("%s inválido: %r (esperaba enteros separados por coma)" % (what, text))

    def _op_move(self, args):
        self._need(args, 2, "move <card_id> <column_id>")
        k = self._card_or_fail(args[0])
        try:
            col_id = int(args[1])
        except ValueError:
            raise ConnectorError("column_id inválido: %r" % args[1])
        col = next((c for c in self._board().get("columns", []) if c.get("id") == col_id), None)
        if col is None:
            raise ConnectorError("no existe la columna %s en el tablero." % col_id)
        k["column"] = col["key"]
        self._save_card(k)
        self._brief(k)

    def _set_archived(self, args, value):
        self._need(args, 1, "archive|unarchive <card_id>")
        k = self._card_or_fail(args[0])
        k["archived"] = value
        self._save_card(k)
        self._brief(k)

    def _op_archive(self, args):
        self._set_archived(args, True)

    def _op_unarchive(self, args):
        self._set_archived(args, False)

    def _op_assign(self, args):
        self._need(args, 2, "assign <card_id> <user_ids,coma>")
        k = self._card_or_fail(args[0])
        k["assignees"] = self._ints(args[1], "user_ids")
        self._save_card(k)
        self._brief(k)

    def _op_comment_card(self, args):
        self._need(args, 2, "comment-card <card_id> <message> [parent_comment_id]")
        k = self._card_or_fail(args[0])
        items = self._sidecar(k["number"], ".comments.json", [])
        parent = None
        if len(args) > 2 and args[2]:
            parent = self._ints(args[2], "parent_comment_id")[0]
            if not any(c.get("id") == parent for c in items):
                raise ConnectorError("no existe el comentario padre %s." % parent)
        c = {"id": self._next_id("comment"), "message": args[1], "parent_comment_id": parent,
             "created_at": self._now()}
        items.append(c)
        self._save_sidecar(k["number"], ".comments.json", items)
        print(json.dumps(c, ensure_ascii=False))

    def _tag_change(self, args, add):
        self._need(args, 2, "tag-add|tag-remove <card_id> <tag_id>")
        k = self._card_or_fail(args[0])
        tag_id = self._ints(args[1], "tag_id")[0]
        tag = next((t for t in self._board().get("tags", []) if t.get("id") == tag_id), None)
        if tag is None:
            raise ConnectorError("no existe la etiqueta %s en el tablero." % tag_id)
        names = [t for t in k["tags"] if t != tag["name"]]
        if add:
            names.append(tag["name"])
        k["tags"] = names
        self._save_card(k)
        now = self._find(k["number"])
        has = tag["name"] in now["tags"]
        self._brief(now)
        if has != add:
            raise SystemExit(3)

    def _op_tag_add(self, args):
        self._tag_change(args, True)

    def _op_tag_remove(self, args):
        self._tag_change(args, False)

    def _op_attach(self, args):
        self._need(args, 2, "attach <card_id> <ruta> [título]")
        k = self._card_or_fail(args[0])
        src = args[1]
        if not os.path.isfile(src):
            raise ConnectorError("no existe el archivo %s" % src)
        orig = os.path.basename(src)
        number = board_files.validate_number(k["number"])
        items = self._sidecar(number, ".attachments.json", [])
        aid = self._next_id("attachment")
        file_name = "%d-%s" % (aid, orig)
        folder = os.path.join(self.cards_path, number + ".attachments")
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(src, os.path.join(folder, file_name))
        a = {"id": aid, "title": args[2] if len(args) > 2 else orig, "original_name": orig,
             "file_name": file_name, "created_at": self._now()}
        items.append(a)
        self._save_sidecar(number, ".attachments.json", items)
        print(json.dumps(a, ensure_ascii=False))

    def _op_attach_delete(self, args):
        self._need(args, 1, "attach-delete <attachment_id>")
        for k in self._cards():
            number = board_files.validate_number(k["number"])
            items = self._sidecar(number, ".attachments.json", [])
            for a in items:
                if str(a.get("id")) == str(args[0]):
                    items.remove(a)
                    self._save_sidecar(number, ".attachments.json", items)
                    path = os.path.join(self.cards_path, number + ".attachments", os.path.basename(a.get("file_name") or ""))
                    if a.get("file_name") and os.path.isfile(path):
                        os.remove(path)
                    print(json.dumps({"ok": True, "deleted": a["id"]}))
                    return
        raise ConnectorError("no se encontró el adjunto %s" % args[0])

    def _checklists(self, k):
        return self._sidecar(k["number"], ".checklists.json", [])

    def _op_checklist(self, args):
        self._need(args, 2, "checklist <card_id> <title>")
        k = self._card_or_fail(args[0])
        lists = self._checklists(k)
        ch = {"id": self._next_id("checklist"), "card_id": k["id"], "title": args[1], "items": []}
        lists.append(ch)
        self._save_sidecar(k["number"], ".checklists.json", lists)
        print(json.dumps(ch, ensure_ascii=False))

    def _all_checklists(self):
        for k in self._cards():
            yield k, self._checklists(k)

    def _op_checklist_item(self, args):
        self._need(args, 2, "checklist-item <checklist_id> <title>")
        for k, lists in self._all_checklists():
            for ch in lists:
                if str(ch.get("id")) == str(args[0]):
                    top = max([i["id"] for _, ls in self._all_checklists() for c in ls for i in c["items"]] or [0])
                    item = {"id": top + 1, "checklist_id": ch["id"], "title": args[1], "percent": 0, "is_done": False}
                    ch["items"].append(item)
                    self._save_sidecar(k["number"], ".checklists.json", lists)
                    print(json.dumps(item, ensure_ascii=False))
                    return
        raise ConnectorError("no se encontró la lista de verificación %s." % args[0])

    def _op_item_update(self, args):
        self._need(args, 1, "item-update <item_id> key=value ...")
        fields = sorted(self._ITEM_FIELDS)
        payload = {}
        for kv in args[1:]:
            k, sep, v = kv.partition("=")
            if not sep or k.startswith("-"):
                raise ConnectorError("item-update: argumento inválido %r — la sintaxis es key=value "
                                     "(ej. percent=100 is_done=true), no flags. Campos: %s" % (kv, fields))
            if k not in self._ITEM_FIELDS:
                raise ConnectorError("item-update: campo desconocido %r — el API lo ignoraría en silencio. "
                                     "Campos válidos: %s" % (k, fields))
            if v.isdigit():
                v = int(v)
            elif v.lower() in ("true", "false"):
                v = v.lower() == "true"
            payload[k] = v
        if not payload:
            raise ConnectorError("item-update: no se pasó ningún campo a actualizar.")
        for card, lists in self._all_checklists():
            for ch in lists:
                for item in ch["items"]:
                    if str(item["id"]) == str(args[0]):
                        item.update(payload)
                        self._save_sidecar(card["number"], ".checklists.json", lists)
                        print(json.dumps({"ok": True, "id": item["id"], "title": item.get("title")}, ensure_ascii=False))
                        return
        raise ConnectorError("no se encontró el ítem %s." % args[0])

    def _op_create_card(self, args):
        self._need(args, 2, "create-card '<title>' '<description>' [number=..] [priority_id=..] [tag_ids=1,2] [assignee_ids=1,2]")
        b = self._board()
        extra = {}
        for kv in args[2:]:
            if "=" not in kv:
                raise ConnectorError("argumento inválido (esperaba key=value): %s" % kv)
            key, v = kv.split("=", 1)
            if key not in ("number", "priority_id", "tag_ids", "assignee_ids"):
                raise ConnectorError("campo desconocido: %s" % key)
            extra[key] = v
        tag_names = []
        for tid in self._ints(extra.get("tag_ids", ""), "tag_ids"):
            tag = next((t for t in b.get("tags", []) if t.get("id") == tid), None)
            if tag is None:
                raise ConnectorError("no existe la etiqueta %s en el tablero." % tid)
            tag_names.append(tag["name"])
        if "backlog" not in self._col_by_key(b):
            raise ConnectorError("el tablero no tiene la columna backlog.")
        cid = self._next_id("card")
        number = extra.get("number") or "CARD-%d" % cid
        number = board_files.validate_number(number)
        if self._find(number) is not None:
            raise ConnectorError("ya existe la tarjeta %s." % number)
        now = self._now()
        k = {"id": cid, "number": number, "title": args[0], "column": "backlog", "tags": tag_names,
             "assignees": self._ints(extra.get("assignee_ids", ""), "assignee_ids"),
             "order": max([c["order"] for c in self._cards()] or [0]) + 1, "archived": False,
             "created_at": now, "updated_at": now, "description": args[1]}
        self._save_card(k)
        self._brief(k)
