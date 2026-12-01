"""Repos válidos de una tarjeta de cola en `run_queue.validate` (incluye `task-board`)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import run_queue  # noqa: E402


def queue(*cards):
    return {"cards": [dict(number=f"C{i}", id=100 + i, repos=r, depends=[]) for i, r in enumerate(cards)]}


class QueueReposTest(unittest.TestCase):
    def test_accepts_back_front_and_task_board(self):
        for repos in (["back"], ["front"], ["task-board"], ["back", "task-board"]):
            self.assertEqual(run_queue.validate(queue(repos), 2), [], repos)

    def test_rejects_unknown_repo(self):
        errs = run_queue.validate(queue(["app"]), 2)
        self.assertTrue(any("repos" in e for e in errs))

    def test_rejects_more_than_size_gate(self):
        errs = run_queue.validate(queue(["back", "front", "task-board"]), 2)
        self.assertTrue(any("size_gate" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
