"""CLI `kanban_api.py qa-errors` con el conector de archivos, sin red ni token."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SCRIPTS = os.path.join(ROOT, ".claude", "skills", "kanban-orchestrator", "scripts")
KANBAN = os.path.join(SCRIPTS, "kanban_api.py")
COLS = ["backlog", "sprint", "en_desarrollo", "por_probar", "pruebas_erroneas", "pruebas_ok",
        "liberado", "archivado"]


class QAErrorsCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        global FOLDER
        FOLDER = "zz-test-qa-errors-cli-" + os.path.basename(self.tmp)
        self.addCleanup(shutil.rmtree, os.path.join(ROOT, "qa", FOLDER), True)
        bdir = os.path.join(self.tmp, "board")
        os.makedirs(os.path.join(bdir, "cards"))
        with open(os.path.join(bdir, "board.json"), "w") as f:
            json.dump({"id": 1, "name": "T",
                       "columns": [{"id": 10 + i, "key": k, "name": k} for i, k in enumerate(COLS)],
                       "tags": [{"id": 1, "name": "ia"}]}, f)
        self.cfg = os.path.join(self.tmp, "config.json")
        with open(self.cfg, "w") as f:
            json.dump({"board_connector": "files", "board_files": {"dir": bdir},
                       "columns": {"liberado": 16, "archivado": 17}, "tags": {"ia": 1}}, f)

    def cli(self, *args, code=0):
        env = dict(os.environ, KANBAN_CONFIG=self.cfg)
        r = subprocess.run([sys.executable, KANBAN, "qa-errors", *args], capture_output=True,
                           text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, code, r.stderr)
        return r

    def test_add_list_status_without_card(self):
        self.assertEqual(json.loads(self.cli("list", FOLDER).stdout)["origin"], "none")
        self.cli("add", FOLDER, "Boton roto", "--evidence", "img.png")
        res = json.loads(self.cli("list", FOLDER).stdout)
        self.assertEqual(res["origin"], "file")
        self.assertEqual(res["errors"][0]["description"], "Boton roto")
        self.cli("set-status", FOLDER, "1", "corregido")
        self.assertEqual(json.loads(self.cli("list", FOLDER).stdout)["errors"][0]["status"], "corregido")
        self.assertEqual(json.loads(subprocess.run(
            [sys.executable, KANBAN, "cards"], capture_output=True, text=True,
            env=dict(os.environ, KANBAN_CONFIG=self.cfg)).stdout), [])
        self.cli("set-status", FOLDER, "9", "corregido", code=2)

    def test_add_with_card_mirrors_comment(self):
        env = dict(os.environ, KANBAN_CONFIG=self.cfg)
        subprocess.run([sys.executable, KANBAN, "create-card", "T", "d", "number=C-1", "tag_ids=1"],
                       capture_output=True, text=True, env=env, check=True)
        self.cli("add", FOLDER, "Falla uno", "--source", "manual", "--card", "C-1")
        out = subprocess.run([sys.executable, KANBAN, "card-comments", "C-1"],
                             capture_output=True, text=True, env=env, check=True).stdout
        msgs = [c.get("message", "") for c in json.loads(out)]
        self.assertTrue(any(m.startswith("### ERROR-QA #1\nFuente: manual\nFalla uno") for m in msgs), msgs)

    def test_add_with_unsupported_card_warns_and_continues(self):
        r = self.cli("add", FOLDER, "Otra", "--card", "NO-EXISTE")
        self.assertEqual(json.loads(self.cli("list", FOLDER).stdout)["errors"][0]["description"], "Otra")

    def test_import_xlsx_no_duplicates(self):
        sys.path.insert(0, SCRIPTS)
        import kanban_api
        rows = [{"numero": 3, "prueba": "Login", "ruta": "Menu", "comentarios": "x"},
                {"numero": 5, "prueba": "Salir", "ruta": None, "comentarios": None}]
        xlsx = os.path.join(self.tmp, "a.xlsx")
        open(xlsx, "wb").close()
        for expected in (2, 0):
            with mock.patch.object(kanban_api, "_read_xlsx_fallas", return_value=rows), \
                    mock.patch.object(kanban_api, "REPO_ROOT", ROOT), \
                    mock.patch("builtins.print") as pr:
                kanban_api.cmd_qa_errors(["import-xlsx", FOLDER, xlsx])
            self.assertEqual(json.loads(pr.call_args[0][0])["count"], expected)
        sys.path.insert(0, SCRIPTS)
        import qa_errors
        errs = qa_errors.read_errors(ROOT, FOLDER)
        self.assertEqual([e["source"] for e in errs],
                         ["QA Consultor (fila 3)", "QA Consultor (fila 5)"])


if __name__ == "__main__":
    unittest.main()
