"""AdminConnector: delega en kanban_api.cmd_* sin cambiar la salida."""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import kanban_api  # noqa: E402
from board_connector import OPERATIONS, get_connector  # noqa: E402
from board_connector_admin import AdminConnector  # noqa: E402

CFG = {"board_id": 1, "tags": {"ia": 7}, "columns": {"liberado": 9, "archivado": 10}}
BOARD = {"columns": [{"id": 1, "name": "Col"}]}
CARDS = [{"id": 5, "number": "F-1", "title": "t", "column_id": 1, "tags": [{"id": 7, "name": "IA"}]}]


def capture(fn):
    out = io.StringIO()
    with mock.patch.object(kanban_api, "_all_cards", return_value=(BOARD, list(CARDS))), \
            mock.patch.object(kanban_api, "api", return_value={}), \
            mock.patch.object(kanban_api, "unwrap", return_value=[]), \
            contextlib.redirect_stdout(out):
        fn()
    return out.getvalue()


class AdminConnectorTest(unittest.TestCase):
    def test_cards_same_output(self):
        direct = capture(lambda: kanban_api.cmd_cards(CFG, []))
        via = capture(lambda: AdminConnector(CFG).run("cards", []))
        self.assertTrue(direct)
        self.assertEqual(direct, via)

    def test_move_calls_same_api(self):
        with mock.patch.object(kanban_api, "api", return_value={}) as api, contextlib.redirect_stdout(io.StringIO()):
            AdminConnector(CFG).run("move", ["12", "3"])
        api.assert_called_once_with(CFG, "POST", "kanban/cards/12/move", {"to_column_id": 3})

    def test_operations_match_contract(self):
        self.assertEqual(sorted(AdminConnector().operations()), sorted(OPERATIONS))

    def test_unknown_operation(self):
        with self.assertRaises(NotImplementedError):
            AdminConnector().run("nope", [])

    def test_get_connector_default_is_admin(self):
        self.assertIsInstance(get_connector(CFG), AdminConnector)

    def test_main_dispatches_through_connector(self):
        with mock.patch.object(kanban_api, "load_config", return_value=CFG), \
                mock.patch.object(sys, "argv", ["kanban_api.py", "move", "12", "3"]), \
                mock.patch.object(kanban_api, "api", return_value={}) as api, \
                mock.patch.object(AdminConnector, "run", autospec=True) as run:
            kanban_api.main()
        run.assert_called_once()
        self.assertEqual(run.call_args.args[1:], ("move", ["12", "3"]))
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
