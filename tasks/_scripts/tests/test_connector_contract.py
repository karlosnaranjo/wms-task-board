"""Contrato del conector de tablero: operaciones, selección por config y errores."""
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import board_connector  # noqa: E402
import kanban_api  # noqa: E402


class ConnectorContractTest(unittest.TestCase):
    def test_operations_match_commands(self):
        self.assertEqual(set(board_connector.OPERATIONS), set(kanban_api.COMMANDS))

    def test_default_is_admin(self):
        class Fake(board_connector.BoardConnector):
            def __init__(self, cfg):
                self.cfg = cfg

        fake = types.ModuleType("board_connector_admin")
        fake.AdminConnector = Fake
        with mock.patch.dict(sys.modules, {"board_connector_admin": fake}):
            self.assertIsInstance(board_connector.get_connector({}), Fake)
            self.assertIsInstance(board_connector.get_connector({"board_connector": "admin"}), Fake)

    def test_unknown_connector_raises(self):
        with self.assertRaises(board_connector.ConnectorError):
            board_connector.get_connector({"board_connector": "otro"})

    def test_run_unknown_operation_fails(self):
        with self.assertRaises(NotImplementedError):
            board_connector.BoardConnector().run("no-existe", [])

    def test_run_unsupported_and_supported(self):
        class One(board_connector.BoardConnector):
            def _op_board(self, args):
                return args

        c = One()
        self.assertEqual(c.operations(), ["board"])
        self.assertEqual(c.run("board", ["x"]), ["x"])
        with self.assertRaises(NotImplementedError):
            c.run("cards", [])


if __name__ == "__main__":
    unittest.main()
