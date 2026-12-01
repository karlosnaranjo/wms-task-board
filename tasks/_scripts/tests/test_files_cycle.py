"""Ciclo completo del conector de archivos por el CLI (kanban_api.py), sin red ni token."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
KANBAN = os.path.join(ROOT, ".claude", "skills", "kanban-orchestrator", "scripts", "kanban_api.py")
COLS = ["backlog", "sprint", "en_desarrollo", "por_probar", "pruebas_erroneas", "pruebas_ok",
        "liberado", "archivado"]


class FilesCycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bdir = os.path.join(self.tmp, "board")
        os.makedirs(os.path.join(self.bdir, "cards"))
        with open(os.path.join(self.bdir, "board.json"), "w") as f:
            json.dump({"id": 1, "name": "T",
                       "columns": [{"id": 10 + i, "key": k, "name": k} for i, k in enumerate(COLS)],
                       "tags": [{"id": 1, "name": "ia"}, {"id": 2, "name": "release"},
                                {"id": 3, "name": "error"}]}, f)
        self.cfg = os.path.join(self.tmp, "config.json")
        with open(self.cfg, "w") as f:
            json.dump({"board_connector": "files", "board_files": {"dir": self.bdir},
                       "columns": {"liberado": 16, "archivado": 17},
                       "tags": {"ia": 1, "release": 2, "error": 3}}, f)

    def cli(self, *args, code=0):
        env = dict(os.environ, KANBAN_CONFIG=self.cfg)
        r = subprocess.run([sys.executable, KANBAN, *args], capture_output=True, text=True,
                           env=env, timeout=60)
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout

    def test_full_cycle(self):
        self.cli("create-card", "Titulo", "desc", "number=C-1", "tag_ids=1")
        cards = json.loads(self.cli("cards"))
        self.assertEqual([c["number"] for c in cards], ["C-1"])
        self.assertTrue(cards[0]["managed"])
        for i in (11, 12, 13, 14, 15):  # sprint .. pruebas_ok
            self.cli("move", "C-1", str(i))
        self.assertEqual(json.loads(self.cli("cards"))[0]["column_id"], 15)
        c = json.loads(self.cli("comment-card", "C-1", "hola"))
        r = json.loads(self.cli("comment-card", "C-1", "resp", str(c["id"])))
        self.assertEqual(r["parent_comment_id"], c["id"])
        self.cli("tag-add", "C-1", "2")
        self.assertIn("release", json.loads(self.cli("cards"))[0]["tags"])
        src = os.path.join(self.tmp, "a.txt")
        with open(src, "w") as f:
            f.write("datos")
        a = json.loads(self.cli("attach", "C-1", src))
        self.assertEqual(len(json.loads(self.cli("attachments", "C-1"))), 1)
        out = os.path.join(self.tmp, "out.txt")
        self.cli("attach-download", str(a["id"]), out)
        with open(out) as f:
            self.assertEqual(f.read(), "datos")
        ch = json.loads(self.cli("checklist", "C-1", "Lista"))
        it = json.loads(self.cli("checklist-item", str(ch["id"]), "paso"))
        self.cli("item-update", str(it["id"]), "percent=100", "is_done=true")
        self.cli("archive", "C-1")
        self.assertEqual(json.loads(self.cli("cards")), [])

    def test_admin_still_requires_token(self):
        for cfg in ({"admin_api": {"token": ""}}, {"board_connector": "admin", "admin_api": {}}):
            with open(self.cfg, "w") as f:
                json.dump(cfg, f)
            self.cli("cards", code=1)

    def test_scripts_go_through_kanban_api(self):
        for name in ("gen_tasks.py", "task_status.py"):
            with open(os.path.join(ROOT, "tasks", "_scripts", name)) as f:
                src = f.read()
            self.assertIn("kanban_api.py", src)
            self.assertNotIn("urllib", src)
            self.assertNotIn("admin_api", src)


if __name__ == "__main__":
    unittest.main()
