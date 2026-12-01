"""Pruebas de agent/procs.py (registro de procesos lanzados)."""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime

from agent import procs


class ProcsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="procs-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_register_writes_record(self):
        rec = procs.register(self.dir, "job-1", os.getpid())
        path = os.path.join(self.dir, "procs", "job-1.json")
        with open(path) as fh:
            data = json.load(fh)
        self.assertEqual(data, rec)
        self.assertEqual(data["jobId"], "job-1")
        self.assertEqual(data["pgid"], os.getpid())
        datetime.fromisoformat(data["started_at"])
        self.assertIsInstance(data["starttime"], int)
        self.assertEqual(data["starttime"], procs.read_starttime(os.getpid()))
        self.assertEqual(sorted(os.listdir(os.path.join(self.dir, "procs"))), ["job-1.json"])  # sin temporales

    def test_starttime_null_when_process_missing(self):
        self.assertIsNone(procs.read_starttime(2 ** 22 + 12345))
        self.assertIsNone(procs.register(self.dir, "job-2", 2 ** 22 + 12345)["starttime"])

    def test_unregister_and_list(self):
        procs.register(self.dir, "a", os.getpid())
        procs.register(self.dir, "b", os.getpid())
        self.assertEqual({r["jobId"] for r in procs.list_records(self.dir)}, {"a", "b"})
        self.assertTrue(procs.unregister(self.dir, "a"))
        self.assertFalse(procs.unregister(self.dir, "a"))
        self.assertEqual([r["jobId"] for r in procs.list_records(self.dir)], ["b"])

    def test_list_empty_and_corrupt(self):
        self.assertEqual(procs.list_records(os.path.join(self.dir, "nada")), [])
        procs.register(self.dir, "ok", os.getpid())
        with open(os.path.join(self.dir, "procs", "roto.json"), "w") as fh:
            fh.write("{no es json")
        self.assertEqual([r["jobId"] for r in procs.list_records(self.dir)], ["ok"])

    def test_register_overwrites_same_job(self):
        procs.register(self.dir, "j", 111)
        procs.register(self.dir, "j", 222)
        records = procs.list_records(self.dir)
        self.assertEqual([(r["jobId"], r["pgid"]) for r in records], [("j", 222)])


if __name__ == "__main__":
    unittest.main()
