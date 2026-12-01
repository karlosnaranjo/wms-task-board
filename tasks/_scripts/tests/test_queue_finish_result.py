"""`run_queue.finish` decide por la ÚLTIMA línea del resultado: citar «RESULTADO: BLOQUEADA» en el cuerpo no bloquea la tarjeta."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import run_queue  # noqa: E402


class FakeQueue:
    accounts = None

    def __init__(self, merged):
        self.merged, self.state, self.saved = merged, {"C1": {"status": "running", "attempts": 1}}, 0

    def st(self, n):
        return self.state[n]

    def is_merged(self, n):
        return self.merged

    def save(self):
        self.saved += 1


def run_with(result_text):
    fd, path = tempfile.mkstemp(suffix=".log")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"type": "result", "result": result_text, "total_cost_usd": 0.1}, separators=(",", ":")) + "\n")
    return {"t0": time.time(), "log": path, "watch": None}, path


class FinishResultTest(unittest.TestCase):
    def finish(self, text, merged):
        q = FakeQueue(merged)
        run, path = run_with(text)
        try:
            run_queue.finish(q, "C1", run, "exit")
        finally:
            os.remove(path)
        return q.st("C1")

    def test_quoted_blocked_line_in_body_does_not_block(self):
        s = self.finish("Contrato: `RESULTADO: BLOQUEADA [codigo] — motivo` documentado.\nRESULTADO: OK", True)
        self.assertEqual(s["status"], "done")

    def test_real_blocked_last_line_fails(self):
        s = self.finish("Intento.\nRESULTADO: BLOQUEADA — supera el size_gate", False)
        self.assertEqual(s["status"], "failed")

    def test_ok_not_merged_retries(self):
        s = self.finish("Hecho.\nRESULTADO: OK", False)
        self.assertEqual(s["status"], "pending")


if __name__ == "__main__":
    unittest.main()
