import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import queue_guard  # noqa: E402


def event(five=None, seven=None, resets=4102444800, status="allowed"):
    wins = {}
    if five is not None:
        wins["five_hour"] = {"utilization": five}
    if seven is not None:
        wins["seven_day"] = {"utilization": seven}
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": status, "resetsAt": resets, "unifiedWindows": wins}}) + "\n"


class QueueGuardAccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.quota = os.path.join(self.tmp.name, "cache", "quota.json")
        patcher = mock.patch.object(queue_guard, "QUOTA_FILE", self.quota)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.log = os.path.join(self.tmp.name, "session.log")
        open(self.log, "w").close()

    def append(self, text):
        with open(self.log, "a") as f:
            f.write(text)

    def test_without_account_keeps_legacy_behaviour(self):
        queue_guard.write_quota(0.5, 4102444800, "allowed")
        self.assertEqual(os.listdir(os.path.dirname(self.quota)), ["quota.json"])
        raw = queue_guard.read_quota()
        self.assertEqual(set(raw), {"util", "resetsAt", "status", "ts"})
        self.assertEqual(raw["util"], 0.5)
        self.assertEqual(queue_guard.quota_wait_seconds(), 0)
        queue_guard.write_quota(0.99, 4102444800, "allowed")
        self.assertGreater(queue_guard.quota_wait_seconds(), 0)

    def test_read_quota_missing_is_empty(self):
        self.assertEqual(queue_guard.read_quota(), {})
        self.assertEqual(queue_guard.read_quota("nadie"),
                         {"five_hour": None, "seven_day": None, "resets_at": None, "status": None})

    def test_write_with_account_creates_both_files(self):
        queue_guard.write_quota(0.3, 4102444800, "allowed", account="main", seven_day=0.7)
        d = os.path.dirname(self.quota)
        self.assertEqual(sorted(os.listdir(d)), ["quota.json", "quota.main.json"])
        self.assertNotIn("sevenDay", queue_guard.read_quota())
        self.assertEqual(queue_guard.read_quota("main"),
                         {"five_hour": 0.3, "seven_day": 0.7, "resets_at": 4102444800, "status": "allowed"})
        self.assertEqual(queue_guard.read_quota("otra")["five_hour"], None)

    def test_accounts_are_independent(self):
        queue_guard.write_quota(0.1, 4102444800, "allowed", account="a", seven_day=0.2)
        queue_guard.write_quota(0.9, 4102444800, "allowed", account="b", seven_day=0.8)
        self.assertEqual(queue_guard.read_quota("a")["seven_day"], 0.2)
        self.assertEqual(queue_guard.read_quota("b")["seven_day"], 0.8)

    def test_account_name_cannot_escape_cache_dir(self):
        queue_guard.write_quota(0.1, 4102444800, "allowed", account="../../x", seven_day=0.2)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["cache", "session.log"])
        self.assertEqual(queue_guard.read_quota("../../x")["seven_day"], 0.2)

    def test_watch_usage_with_seven_day(self):
        w = queue_guard.Watch(self.log, account="main")
        self.append(event(five=0.4, seven=0.6))
        self.assertEqual(w.usage(), {"five_hour": 0.4, "seven_day": 0.6, "resets_at": 4102444800, "status": "allowed"})
        self.assertEqual(queue_guard.read_quota("main")["seven_day"], 0.6)
        self.assertIsNone(w.verdict())

    def test_watch_usage_without_seven_day(self):
        w = queue_guard.Watch(self.log, account="main")
        self.append(event(five=0.4))
        u = w.usage()
        self.assertEqual(u["five_hour"], 0.4)
        self.assertIsNone(u["seven_day"])
        self.assertIsNone(queue_guard.read_quota("main")["seven_day"])

    def test_watch_usage_empty_log(self):
        w = queue_guard.Watch(self.log)
        self.assertEqual(w.usage(), {"five_hour": None, "seven_day": None, "resets_at": None, "status": None})

    def test_watch_without_account_writes_only_shared_file(self):
        w = queue_guard.Watch(self.log)
        self.append(event(five=0.97, seven=0.1))
        w.poll()
        self.assertEqual(os.listdir(os.path.dirname(self.quota)), ["quota.json"])
        self.assertGreater(queue_guard.quota_wait_seconds(), 0)

    def test_watch_limit_status_marks_quota_hit(self):
        w = queue_guard.Watch(self.log, account="main")
        self.append(event(five=1.0, seven=0.5, status="rejected"))
        self.assertEqual(w.verdict(), "cuota agotada")
        self.assertEqual(queue_guard.read_quota("main")["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
