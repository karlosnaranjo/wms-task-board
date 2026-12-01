"""Ciclo completo por `kanban_api.py` con `board_connector=factory` contra el servidor falso."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
KANBAN = os.path.join(ROOT, ".claude", "skills", "kanban-orchestrator", "scripts", "kanban_api.py")
TASK_STATUS = os.path.join(ROOT, "tasks", "_scripts", "task_status.py")
from test_board_factory_client import Fake  # noqa: E402
import test_connector_factory_read as R  # noqa: E402
import test_connector_factory_write as W  # noqa: E402


class FactoryCycleTest(unittest.TestCase):
    def setUp(self):
        Fake.state = {"card": dict(R.DETAIL, labels=list(R.DETAIL["labels"]))}
        self.srv = HTTPServer(("127.0.0.1", 0), W.Api)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        cfg = {"board_connector": "factory",
               "board_factory": {"base_url": "http://127.0.0.1:%d" % self.srv.server_port,
                                 "project_id": "proj", "email_env": "TB_E", "password_env": "TB_P",
                                 "dir": os.path.join(self.tmp.name, "state")}}
        self.cfg_path = os.path.join(self.tmp.name, "config.json")
        with open(self.cfg_path, "w") as f:
            json.dump(cfg, f)
        self.env = dict(os.environ, KANBAN_CONFIG=self.cfg_path, TB_E="a@b.test", TB_P="pw")

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def kb(self, *args):
        r = subprocess.run([sys.executable, KANBAN, *args], env=self.env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_cycle(self):
        out = self.kb("create-card", "Nueva", "desc", "number=50")
        self.assertTrue(out)
        self.assertEqual(Fake.state["created"]["number"], "50")
        cards = self.kb("cards", "1")
        self.assertTrue(cards)
        self.assertEqual(self.kb("move", "7", "2")["column_id"], 2)  # sprint
        ch = self.kb("checklist", "7", "Sprint 1")
        item = self.kb("checklist-item", str(ch["id"]), "TASK-1 — algo")  # contrato de gen_tasks
        self.assertEqual((ch["id"], item["id"]), (1, 1))
        self.assertEqual(self.kb("comment-card", "7", "hola")["id"], "m9")
        f = os.path.join(self.tmp.name, "x.txt")
        with open(f, "w") as fh:
            fh.write("hola")
        self.assertEqual(self.kb("attach", "7", f)["id"], "a2")
        self.assertEqual(self.kb("move", "7", "1")["column_id"], 1)
        methods = [(w[0], w[1]) for w in Fake.state["writes"]]
        self.assertIn(("POST", "cards/u1/attachments"), methods)

    def test_task_status_against_connector(self):
        ch = self.kb("checklist", "7", "Sprint 1")
        item = self.kb("checklist-item", str(ch["id"]), "TASK-1 — algo")
        d = os.path.join(self.tmp.name, "plan")
        os.makedirs(d)
        md = os.path.join(d, "TASK-1-algo.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("# TASK-1 — algo\n\nStatus: TODO\nStarted at: —\nCompleted at: —\n"
                    "Kanban checklist item: %d\n\n## Historial\n" % item["id"])
        r = subprocess.run([sys.executable, TASK_STATUS, "--dir", d, "start", "1"], env=self.env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(md, encoding="utf-8") as fh:
            self.assertIn("Status: IN_PROGRESS", fh.read())
        with open(os.path.join(self.tmp.name, "state", "7.local.json")) as f:
            it = json.load(f)["checklists"][0]["items"][0]
        self.assertIn("IN PROGRESS", it["title"])


if __name__ == "__main__":
    unittest.main()
