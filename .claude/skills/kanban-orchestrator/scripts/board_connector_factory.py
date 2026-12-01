"""Conector `factory`: el tablero es el del back de Factory (HTTP). Lectura y escritura.

Mismo formato JSON por `print` que el conector `files`. Ids enteros del contrato: columna = `position`,
etiqueta = índice por nombre, tarjeta = `number`.
"""
import json
import os
import re
import sys

import board_factory
import board_files
from board_connector import BoardConnector, ConnectorError

PER_PAGE = 500
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
SECRET_KEYS = ("token", "password", "clave", "secret")


def _out(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _mask(value):
    if isinstance(value, dict):
        return {k: ("***" + str(v)[-4:] if any(s in k.lower() for s in SECRET_KEYS) and isinstance(v, str)
                    else _mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


class FactoryConnector(BoardConnector):
    name = "factory"

    def __init__(self, cfg=None, client=None):
        self.cfg = cfg or {}
        self._client = client

    # ---- helpers ----
    @property
    def client(self):
        if self._client is None:
            self._client = board_factory.BoardFactoryClient.from_config(self.cfg)
        return self._client

    def _columns(self):
        return self.client.request("GET", "columns") or []

    def _labels(self):
        return self.client.request("GET", "labels") or []

    def _paged(self, path, query=None):
        out, page = [], 1
        while True:
            q = dict(query or {}, page=page, perPage=PER_PAGE)
            res = self.client.request("GET", path, query=q) or {}
            data = res.get("data") or []
            out.extend(data)
            if not data or len(out) >= int(res.get("total") or 0):
                return out
            page += 1

    # ---- estado local (sidecar <dir>/<number>.local.json): asignados, archivado y checklists ----
    @property
    def local_path(self):
        d = (self.cfg.get("board_factory") or {}).get("dir") or "board-factory"
        return board_files.board_dir(REPO_ROOT, d)

    def _local_file(self, number):
        return os.path.join(self.local_path, board_files.validate_number(number) + ".local.json")

    def _local(self, number):
        data = board_files.load_json(self._local_file(number), {})
        return {"assignees": list(data.get("assignees") or []), "archived": bool(data.get("archived")),
                "checklists": list(data.get("checklists") or [])}

    def _save_local(self, number, data):
        board_files.save_json(self._local_file(number), data)

    def _all_local(self):
        """Itera (number, estado) de todos los sidecars existentes."""
        if not os.path.isdir(self.local_path):
            return
        for name in sorted(os.listdir(self.local_path)):
            if name.endswith(".local.json") and not name.startswith("."):
                number = name[:-len(".local.json")]
                try:
                    yield board_files.validate_number(number), self._local(number)
                except board_files.BoardFilesError:
                    continue

    def _is_archived(self, number):
        if number is None:
            return False
        try:
            return self._local(number)["archived"]
        except board_files.BoardFilesError:
            return False

    def _detail(self, ref):
        """Detalle del back por `number` (o UUID); None si no existe."""
        ref = str(ref)
        path = "cards/by-number/" + ref if re.fullmatch(r"\d+", ref) else "cards/" + ref
        try:
            return self.client.request("GET", path)
        except ConnectorError:
            self._columns()  # si esto también falla, el error era de conexión/sesión y se propaga
            return None

    def _detail_or_fail(self, ref):
        d = self._detail(ref)
        if d is None:
            raise ConnectorError("no se encontró la tarjeta %s en el tablero." % ref)
        return d

    # ---- lectura ----
    def _local_assignees(self, number):
        try:
            return self._local(number)["assignees"] if number is not None else []
        except board_files.BoardFilesError:
            return []

    def _op_config(self, args):
        _out(_mask(json.loads(json.dumps(self.cfg))))

    def _op_board(self, args):
        cols = self._columns()
        bf = self.cfg.get("board_factory") or {}
        _out({"id": bf.get("project_id"), "name": "Factory",
              "columns": {board_factory.column_id(c): c["name"] for c in cols}})

    def _op_tags(self, args):
        ids = board_factory.tag_ids(self._labels())
        _out({i: n for n, i in ids.items()})

    def _op_cards(self, args):
        cols = {c["id"]: c for c in self._columns()}
        ids = board_factory.tag_ids(self._labels())
        ia_tag = (self.cfg.get("tags") or {}).get("ia")
        ccfg = self.cfg.get("columns") or {}
        excluded = {c for c in (ccfg.get("liberado"), ccfg.get("archivado")) if c}
        out = []
        for k in self._paged("cards"):
            col = cols.get(k.get("columnId")) or {}
            cid = board_factory.column_id(col) if col else None
            if cid in excluded or self._is_archived(k.get("number")):
                continue
            names = [t["name"] for t in k.get("labels") or []]
            has_ia = ia_tag is not None and any(ids.get(n) == ia_tag for n in names)
            out.append({
                "id": board_factory.card_id(k), "number": k.get("number"), "title": k.get("title"),
                "column_id": cid, "column": col.get("name"),
                "tags": [ids.get(n) for n in names], "assignees": self._local_assignees(k.get("number")),
                "managed": bool(has_ia), "origin": "tarjeta-IA" if has_ia else None,
                "requirement": None,
            })
        _out(out)

    def _op_card(self, args):
        k = self._detail(args[0])
        if k is None:
            _out(None)
            return
        cols = {c["id"]: c for c in self._columns()}
        ids = board_factory.tag_ids(self._labels())
        col = cols.get(k.get("columnId")) or {}
        _out({
            "id": board_factory.card_id(k), "number": k.get("number"), "title": k.get("title"),
            "description": k.get("description"),
            "column_id": board_factory.column_id(col) if col else None,
            "tags": [{"id": ids.get(t["name"]), "name": t["name"]} for t in k.get("labels") or []],
            "assignees": [{"id": a, "name": str(a)} for a in self._local_assignees(k.get("number"))],
            "attachments": self._attachment_rows(k["id"]),
            "archived_at": "local" if self._is_archived(k.get("number")) else None,
        })

    def _op_card_comments(self, args):
        k = self._detail(args[0])
        if k is None:
            _out([])
            return
        _out([{"id": c["id"], "message": c.get("body"), "parent_comment_id": c.get("parentId"),
               "created_at": c.get("createdAt"), "kind": c.get("kind"), "number": c.get("number")}
              for c in self._paged("cards/%s/comments" % k["id"])])

    def _attachment_rows(self, card_uuid):
        items = self.client.request("GET", "cards/%s/attachments" % card_uuid) or []
        return [{"id": a["id"], "title": a.get("name"), "original_name": a.get("name"),
                 "file_name": a.get("name"), "created_at": a.get("createdAt")} for a in items]

    def _op_attachments(self, args):
        k = self._detail_or_fail(args[0])
        _out(self._attachment_rows(k["id"]))

    def _op_attach_download(self, args):
        """`attach-download <attachment_id> <out_path> [tarjeta]`: sin tarjeta busca en las tarjetas visibles."""
        attachment_id, out_path = args[0], args[1]
        if len(args) > 2:
            cards = [self._detail_or_fail(args[2])]
        else:
            cards = self._paged("cards")
        for k in cards:
            if any(str(a["id"]) == str(attachment_id) for a in
                   (self.client.request("GET", "cards/%s/attachments" % k["id"]) or [])):
                self.client.download("cards/%s/attachments/%s/download" % (k["id"], attachment_id), out_path)
                with open(out_path, "rb") as f:
                    size = len(f.read())
                _out({"attachment_id": attachment_id, "saved_to": out_path, "bytes": size})
                return
        raise ConnectorError("no se encontró el adjunto %s" % attachment_id)

    def _op_requirement(self, args):
        raise ConnectorError("el tablero de Factory no tiene requerimientos")

    _op_comment_req = _op_requirement

    def _op_board_processes(self, args):
        _out([])

    def _op_card_times(self, args):
        _out({"card_id": args[0] if args else None, "times": [], "missing_codes": []})


    # ---- escritura ----
    @staticmethod
    def _need(args, n, usage):
        if len(args) < n:
            raise ConnectorError("Uso: " + usage)

    @staticmethod
    def _int(text, what):
        try:
            return int(text)
        except (TypeError, ValueError):
            raise ConnectorError("%s inválido: %r (esperaba un entero)" % (what, text))

    def _brief(self, k):
        cols = {c["id"]: c for c in self._columns()}
        ids = board_factory.tag_ids(self._labels())
        col = cols.get(k.get("columnId"))
        print(json.dumps({"ok": True, "id": board_factory.card_id(k), "number": k.get("number"),
                          "title": k.get("title"),
                          "column_id": board_factory.column_id(col) if col else None,
                          "tags": [ids.get(t["name"]) for t in k.get("labels") or []],
                          "assignees": self._local_assignees(k.get("number")),
                          **({"archived_at": "local"} if self._is_archived(k.get("number")) else {})},
                         ensure_ascii=False))

    def _op_move(self, args):
        self._need(args, 2, "move <card_id> <column_id>")
        k = self._detail_or_fail(args[0])
        want = self._int(args[1], "column_id")
        col = next((c for c in self._columns() if board_factory.column_id(c) == want), None)
        if col is None:
            raise ConnectorError("no existe la columna %s en el tablero." % want)
        self.client.request("POST", "cards/%s/move" % k["id"], {"columnId": col["id"]})
        self._brief(self._detail_or_fail(k["id"]))

    def _op_comment_card(self, args):
        self._need(args, 2, "comment-card <card_id> <message> [parent_comment_id]")
        k = self._detail_or_fail(args[0])
        body = {"kind": "comment", "body": args[1]}
        if len(args) > 2 and args[2]:
            parent = str(args[2])
            roots = [c for c in self._paged("cards/%s/comments" % k["id"])
                     if c.get("kind") == "error" and not c.get("parentId")]
            if not any(str(c["id"]) == parent for c in roots):
                raise ConnectorError("el comentario padre %s no existe o no es un error raíz." % parent)
            body["parentId"] = parent
        c = self.client.request("POST", "cards/%s/comments" % k["id"], body) or {}
        _out({"id": c.get("id"), "message": c.get("body", args[1]), "parent_comment_id": c.get("parentId"),
              "created_at": c.get("createdAt")})

    def _tag_change(self, args, add):
        self._need(args, 2, "tag-add|tag-remove <card_id> <tag_id>")
        k = self._detail_or_fail(args[0])
        tag_id = self._int(args[1], "tag_id")
        labels = self._labels()
        ids = board_factory.tag_ids(labels)
        name = next((n for n, i in ids.items() if i == tag_id), None)
        if name is None:
            raise ConnectorError("no existe la etiqueta %s en el tablero." % tag_id)
        by_name = {lb["name"]: lb["id"] for lb in labels}
        names = [t["name"] for t in k.get("labels") or [] if t["name"] != name]
        if add:
            names.append(name)
        self.client.request("PATCH", "cards/%s" % k["id"], {"labelIds": [by_name[n] for n in names if n in by_name]})
        now = self._detail_or_fail(k["id"])
        has = any(t["name"] == name for t in now.get("labels") or [])
        self._brief(now)
        if has != add:
            raise SystemExit(3)

    def _op_tag_add(self, args):
        self._tag_change(args, True)

    def _op_tag_remove(self, args):
        self._tag_change(args, False)

    def _op_attach(self, args):
        self._need(args, 2, "attach <card_id> <ruta> [título]")
        k = self._detail_or_fail(args[0])
        if not os.path.isfile(args[1]):
            raise ConnectorError("no existe el archivo %s" % args[1])
        a = self.client.upload("cards/%s/attachments" % k["id"], args[1]) or {}
        orig = os.path.basename(args[1])
        _out({"id": a.get("id"), "title": args[2] if len(args) > 2 else orig,
              "original_name": a.get("name", orig), "file_name": a.get("name", orig),
              "created_at": a.get("createdAt")})

    def _op_attach_delete(self, args):
        """`attach-delete <attachment_id> [tarjeta]`: sin tarjeta busca en las tarjetas visibles."""
        self._need(args, 1, "attach-delete <attachment_id> [tarjeta]")
        cards = [self._detail_or_fail(args[1])] if len(args) > 1 else self._paged("cards")
        for k in cards:
            if any(str(a["id"]) == str(args[0]) for a in
                   (self.client.request("GET", "cards/%s/attachments" % k["id"]) or [])):
                self.client.request("DELETE", "cards/%s/attachments/%s" % (k["id"], args[0]))
                _out({"ok": True, "deleted": args[0]})
                return
        raise ConnectorError("no se encontró el adjunto %s" % args[0])

    def _op_create_card(self, args):
        self._need(args, 2, "create-card '<title>' '<description>' [number=..] [tag_ids=1,2]")
        extra = {}
        for kv in args[2:]:
            if "=" not in kv:
                raise ConnectorError("argumento inválido (esperaba key=value): %s" % kv)
            key, v = kv.split("=", 1)
            if key in ("priority_id", "assignee_ids"):
                print("aviso: %s se ignora en el conector factory." % key, file=sys.stderr)
                continue
            if key not in ("number", "tag_ids"):
                raise ConnectorError("campo desconocido: %s" % key)
            extra[key] = v
        col = next((c for c in self._columns() if c.get("code") == "backlog"), None)
        if col is None:
            raise ConnectorError("el tablero no tiene la columna backlog.")
        labels = self._labels()
        by_idx = {i: n for n, i in board_factory.tag_ids(labels).items()}
        by_name = {lb["name"]: lb["id"] for lb in labels}
        label_ids = []
        for part in (extra.get("tag_ids") or "").split(","):
            if part.strip():
                name = by_idx.get(self._int(part.strip(), "tag_ids"))
                if name is None:
                    raise ConnectorError("no existe la etiqueta %s en el tablero." % part.strip())
                label_ids.append(by_name[name])
        body = {"title": args[0], "description": args[1], "columnId": col["id"], "labelIds": label_ids}
        if extra.get("number"):
            if self._detail(extra["number"]) is not None:
                raise ConnectorError("ya existe la tarjeta %s." % extra["number"])
            body["number"] = extra["number"]
        created = self.client.request("POST", "cards", body) or {}
        self._brief(self._detail_or_fail(created.get("id") or created.get("number")))

    # ---- estado local: archivado, asignados y checklists (sin API) ----
    def _local_card(self, ref):
        k = self._detail_or_fail(ref)
        return k, board_files.validate_number(k["number"])

    def _set_archived(self, args, value):
        self._need(args, 1, "archive|unarchive <card_id>")
        k, n = self._local_card(args[0])
        st = self._local(n)
        st["archived"] = value
        self._save_local(n, st)
        self._brief(k)

    def _op_archive(self, args):
        self._set_archived(args, True)

    def _op_unarchive(self, args):
        self._set_archived(args, False)

    def _op_assign(self, args):
        self._need(args, 2, "assign <card_id> <user_ids,coma>")
        k, n = self._local_card(args[0])
        ids = [self._int(x, "user_ids") for x in args[1].split(",") if x.strip()]
        st = self._local(n)
        st["assignees"] = ids
        self._save_local(n, st)
        self._brief(k)

    def _op_checklist(self, args):
        self._need(args, 2, "checklist <card_id> <title>")
        k, n = self._local_card(args[0])
        top = max([c["id"] for _, s in self._all_local() for c in s["checklists"]] or [0])
        ch = {"id": top + 1, "card_id": n, "title": args[1], "items": []}
        st = self._local(n)
        st["checklists"].append(ch)
        self._save_local(n, st)
        _out(ch)

    def _op_checklist_item(self, args):
        self._need(args, 2, "checklist-item <checklist_id> <title>")
        top = max([i["id"] for _, s in self._all_local() for c in s["checklists"] for i in c["items"]] or [0])
        for n, st in self._all_local():
            for ch in st["checklists"]:
                if str(ch.get("id")) == str(args[0]):
                    item = {"id": top + 1, "checklist_id": ch["id"], "title": args[1], "percent": 0, "is_done": False}
                    ch["items"].append(item)
                    self._save_local(n, st)
                    _out(item)
                    return
        raise ConnectorError("no se encontró la lista de verificación %s." % args[0])

    _ITEM_FIELDS = ("title", "percent", "is_done", "start_date", "end_date",
                    "priority_id", "depends_on_item_id", "position", "assignee_ids")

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
                raise ConnectorError("item-update: campo desconocido %r. Campos válidos: %s" % (k, fields))
            if v.isdigit():
                v = int(v)
            elif v.lower() in ("true", "false"):
                v = v.lower() == "true"
            payload[k] = v
        if not payload:
            raise ConnectorError("item-update: no se pasó ningún campo a actualizar.")
        for n, st in self._all_local():
            for ch in st["checklists"]:
                for item in ch["items"]:
                    if str(item["id"]) == str(args[0]):
                        item.update(payload)
                        self._save_local(n, st)
                        _out({"ok": True, "id": item["id"], "title": item.get("title")})
                        return
        raise ConnectorError("no se encontró el ítem %s." % args[0])
