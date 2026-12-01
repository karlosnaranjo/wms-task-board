import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import run_queue  # noqa: E402

compute_run_state = run_queue.compute_run_state
final_run_state = run_queue.final_run_state
apply_order = run_queue.apply_order
cancel_card = run_queue.cancel_card
card_keys = run_queue.card_keys


class ComputeRunStateTest(unittest.TestCase):
    def test_queued_until_first_launch(self):
        self.assertEqual(compute_run_state(False, 0, False, False), "queued")

    def test_running_with_sessions_or_after_launch(self):
        self.assertEqual(compute_run_state(False, 2, True, False), "running")
        self.assertEqual(compute_run_state(False, 0, True, False), "running")

    def test_paused_only_without_sessions(self):
        self.assertEqual(compute_run_state(True, 0, True, False), "paused")
        self.assertEqual(compute_run_state(True, 1, True, False), "running")

    def test_paused_before_first_launch(self):
        self.assertEqual(compute_run_state(True, 0, False, False), "paused")

    def test_cancelled_wins(self):
        self.assertEqual(compute_run_state(True, 1, True, True), "cancelled")


class FinalRunStateTest(unittest.TestCase):
    def test_all_done(self):
        self.assertEqual(final_run_state(["done", "done"], False, "running"), "done")

    def test_failed_or_blocked(self):
        self.assertEqual(final_run_state(["done", "failed"], False, "running"), "failed")
        self.assertEqual(final_run_state(["done", "blocked", "pending"], False, "running"), "failed")

    def test_cancelled_wins_over_failed(self):
        self.assertEqual(final_run_state(["failed", "pending"], True, "cancelled"), "cancelled")

    def test_interrupted_keeps_last_state(self):
        self.assertEqual(final_run_state(["done", "pending"], False, "running"), "running")
        self.assertEqual(final_run_state(["pending"], False, "queued"), "queued")

    def test_empty_selection_keeps_last(self):
        self.assertEqual(final_run_state([], False, "queued"), "queued")


class ApplyOrderTest(unittest.TestCase):
    def test_pause_resume_cancel(self):
        self.assertEqual(apply_order(False, {"seq": 1, "command": "pause"}), (True, False))
        self.assertEqual(apply_order(True, {"seq": 2, "command": "resume"}), (False, False))
        self.assertEqual(apply_order(True, {"seq": 3, "command": "cancel"}), (True, True))

    def test_account_order_only_changes_nothing(self):
        self.assertEqual(apply_order(True, {"seq": 4, "command": None, "account_order": ["a"]}), (True, False))
        self.assertEqual(apply_order(False, {"seq": 5, "command": None}), (False, False))


class CancelCardTest(unittest.TestCase):
    def test_returns_to_pending_without_spending_attempt(self):
        s = {"status": "running", "attempts": 1, "seconds": 10, "note": "x"}
        cancel_card(s, 61.7)
        self.assertEqual(s, {"status": "pending", "attempts": 0, "seconds": 71, "note": "cancelada por orden"})

    def test_attempts_never_negative(self):
        s = {"status": "running", "attempts": 0}
        cancel_card(s, 0)
        self.assertEqual(s["attempts"], 0)


class CardKeysTest(unittest.TestCase):
    def test_ignores_reserved_keys(self):
        state = {"A": {"status": "done"}, "_control_seq": 3, "B": {}}
        self.assertEqual(card_keys(state), ["A", "B"])


if __name__ == "__main__":
    unittest.main()
