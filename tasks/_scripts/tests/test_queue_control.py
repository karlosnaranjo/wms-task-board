import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import queue_control  # noqa: E402


class ReadControlTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "q.control.json")

    def _write(self, content):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(content if isinstance(content, str) else json.dumps(content))

    def test_missing_file(self):
        self.assertIsNone(queue_control.read_control(self.path, 0))

    def test_broken_json(self):
        self._write("{not json")
        self.assertIsNone(queue_control.read_control(self.path, 0))

    def test_not_an_object(self):
        self._write("[1, 2]")
        self.assertIsNone(queue_control.read_control(self.path, 0))

    def test_repeated_seq(self):
        self._write({"seq": 3, "command": "pause"})
        self.assertIsNone(queue_control.read_control(self.path, 3))
        self.assertIsNone(queue_control.read_control(self.path, 5))

    def test_greater_seq(self):
        self._write({"seq": 4, "command": "pause", "account_order": ["k2", "k1"]})
        self.assertEqual(
            queue_control.read_control(self.path, 3),
            {"seq": 4, "command": "pause", "account_order": ["k2", "k1"]},
        )

    def test_without_last_seq(self):
        self._write({"seq": 1, "command": "cancel"})
        self.assertEqual(
            queue_control.read_control(self.path),
            {"seq": 1, "command": "cancel", "account_order": None},
        )

    def test_invalid_command(self):
        self._write({"seq": 9, "command": "explode"})
        self.assertIsNone(queue_control.read_control(self.path, 0))

    def test_only_account_order(self):
        self._write({"seq": 2, "account_order": ["a", "b"]})
        self.assertEqual(
            queue_control.read_control(self.path, 1),
            {"seq": 2, "command": None, "account_order": ["a", "b"]},
        )

    def test_invalid_seq(self):
        for bad in ("3", 3.5, True, None):
            self._write({"seq": bad, "command": "pause"})
            self.assertIsNone(queue_control.read_control(self.path, 0), bad)
        self._write({"command": "pause"})
        self.assertIsNone(queue_control.read_control(self.path, 0))

    def test_invalid_account_order(self):
        self._write({"seq": 2, "account_order": "k1"})
        self.assertIsNone(queue_control.read_control(self.path, 0))
        self._write({"seq": 2, "account_order": [1, 2]})
        self.assertIsNone(queue_control.read_control(self.path, 0))


if __name__ == "__main__":
    unittest.main()
