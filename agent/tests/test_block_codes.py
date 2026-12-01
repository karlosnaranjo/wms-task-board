"""Pruebas de agent/block_codes.py y del bloque de RESULTADO en agent/runner.py."""
import unittest

from agent import block_codes
from agent.runner import parse_result_block, parse_result_line


class DeduceCodeTest(unittest.TestCase):
    def test_phrases(self):
        cases = {
            "Supera el size_gate": "size_gate", "supera el SIZE permitido": "size_gate", "pasó el umbral": "size_gate",
            "Falta información": "missing_info", "plan incompleto": "missing_info",
            "depende de X, aún no fusionada": "depends_on_branch", "la rama no está publicada": "depends_on_branch",
            "Cuota agotada": "quota", "You hit your limit, resets 5pm": "quota",
            "bucle de pruebas": "test_loop", "atasco": "stalled", "sin avance": "stalled",
            "algo raro": "unknown", "": "unknown", None: "unknown",
        }
        for text, code in cases.items():
            self.assertEqual(block_codes.deduce_code(text), code, text)


class EnrichTest(unittest.TestCase):
    def test_blocked_gets_block_without_mutating(self):
        card = {"key": "A", "status": "blocked", "note": "supera el size_gate"}
        status = {"cards": [card, {"key": "B", "status": "done", "note": "umbral"}]}
        out = block_codes.enrich_cards(status)
        self.assertEqual(out["cards"][0]["block"], {"code": "size_gate", "detail": "supera el size_gate"})
        self.assertNotIn("block", card)
        self.assertNotIn("block", out["cards"][1])

    def test_executor_block_respected_and_invalid_replaced(self):
        mine = {"code": "qa_blocked", "detail": "x"}
        out = block_codes.enrich_cards({"cards": [
            {"status": "failed", "note": "umbral", "block": mine},
            {"status": "failed", "result": "r" * 500, "block": {"code": ""}},
            {"status": "blocked", "block": "mal"}]})
        self.assertIs(out["cards"][0]["block"], mine)
        self.assertEqual(out["cards"][1]["block"]["code"], "unknown")
        self.assertEqual(len(out["cards"][1]["block"]["detail"]), 300)
        self.assertEqual(out["cards"][2]["block"], {"code": "unknown", "detail": ""})

    def test_no_cards(self):
        self.assertEqual(block_codes.enrich_cards({"state": "x"}), {"state": "x"})
        self.assertEqual(block_codes.enrich_cards({"cards": None}), {"cards": None})


class ResultBlockTest(unittest.TestCase):
    def test_line_without_brackets_unchanged(self):
        self.assertEqual(parse_result_line("RESULTADO: BLOQUEADA — motivo"), ("BLOQUEADA", "motivo"))
        self.assertEqual(parse_result_line("RESULTADO: OK"), ("OK", None))
        self.assertEqual(parse_result_block("RESULTADO: BLOQUEADA — motivo"), (None, "motivo"))

    def test_bracket_code(self):
        line = "RESULTADO: BLOQUEADA [size_gate] — supera"
        self.assertEqual(parse_result_line(line), ("BLOQUEADA", "supera"))
        self.assertEqual(parse_result_block(line), ("size_gate", "supera"))
        self.assertEqual(parse_result_block("otra cosa"), (None, None))


if __name__ == "__main__":
    unittest.main()
