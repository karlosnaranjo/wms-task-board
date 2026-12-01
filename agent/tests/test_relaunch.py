"""Traducción de `relaunch` a banderas y entorno del ejecutor (funciones puras)."""
import unittest

from agent import queues

CMD = {"kind": "script", "value": "./run_queue.py {queue}"}
ALL = ("only", "stages", "size-gate", "hint")


class RelaunchTests(unittest.TestCase):
    def test_without_relaunch_argv_unchanged(self):
        base = queues.build_argv(CMD, "q.json", ALL, None, None)
        self.assertEqual(base, queues.build_argv(CMD, "q.json", ALL, None, None, None))
        self.assertEqual(base, ["./run_queue.py", "q.json"])
        self.assertEqual(queues.relaunch_env(None, ALL), {})
        self.assertEqual(queues.ignored_relaunch_params(None, ALL), [])

    def test_argv_with_declared_features(self):
        r = {"card": "FAC-1", "stages": ["dev", "qa"], "hint": "x; rm -rf /"}
        argv = queues.build_argv(CMD, "q.json", ALL, None, None, r)
        self.assertEqual(argv[-4:], ["--only", "FAC-1", "--stages", "dev,qa"])
        self.assertNotIn("x; rm -rf /", argv)

    def test_argv_ignores_undeclared(self):
        r = {"card": "FAC-1", "stages": ["dev"]}
        self.assertEqual(queues.build_argv(CMD, "q.json", ("only",), None, None, r)[-2:], ["--only", "FAC-1"])
        self.assertNotIn("--stages", queues.build_argv(CMD, "q.json", ("only",), None, None, r))

    def test_invalid_values_rejected(self):
        for bad in ({"card": "a b"}, {"card": "--x;"}, {"card": "A", "stages": ["ok", "a,b"]}, {"card": "A", "stages": "dev"}):
            with self.assertRaises(ValueError):
                queues.build_argv(CMD, "q.json", ALL, None, None, bad)

    def test_env(self):
        r = {"card": "A", "sizeGate": 8, "hint": "usa X"}
        self.assertEqual(queues.relaunch_env(r, ALL), {"QUEUE_SIZE_GATE": "8", "QUEUE_HINT": "usa X"})
        self.assertEqual(queues.relaunch_env(r, ("only",)), {})

    def test_ignored(self):
        r = {"card": "A", "stages": ["dev"], "sizeGate": 8, "hint": "h"}
        self.assertEqual(queues.ignored_relaunch_params(r, ("only",)),
                         [("stages", "stages"), ("sizeGate", "size-gate"), ("hint", "hint")])
        self.assertEqual(queues.ignored_relaunch_params(r, ()), [("card", "only")] + queues.ignored_relaunch_params(r, ("only",)))


if __name__ == "__main__":
    unittest.main()
