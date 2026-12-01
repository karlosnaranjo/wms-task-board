import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import queue_status  # noqa: E402

NOW = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)
CARDS = [
    {"key": "101", "id": 101, "title": "A", "repos": ["back"], "account": "main"},
    {"key": "102", "id": 102, "title": "B", "after": ["101"], "repos": ["front"]},
    {"key": "103", "id": 103, "title": "C"},
    {"key": "104", "id": 104, "title": "D"},
]
STATE = {
    "101": {"status": "done", "attempts": 1, "started": "2026-11-14T10:00:00+00:00", "seconds": 60,
            "note": "RESULTADO: OK"},
    "102": {"status": "blocked", "attempts": 2, "note": "RESULTADO: BLOQUEADA falta decision"},
    "103": {"status": "failed", "attempts": 3, "note": "pruebas rotas"},
}


def build(**kw):
    args = dict(queue_name="q1", cards=CARDS, state=STATE, run_state="running", pid=42, usage=None, now=NOW)
    args.update(kw)
    return queue_status.build_status(**args)


class BuildStatusTest(unittest.TestCase):
    def test_schema_fields(self):
        s = build()
        self.assertEqual((s["schema"], s["queue"], s["project"], s["pid"], s["stage"]), (1, "q1", "factory", 42, "develop"))
        self.assertEqual(s["heartbeat"], "2026-11-14T12:00:00+00:00")
        self.assertEqual(s["stages"], [{"name": "develop", "status": "running", "outcome": None, "notes": ""}])
        self.assertIsNone(s["usage"])

    def test_status_mapping_and_result(self):
        by = {c["key"]: c for c in build()["cards"]}
        self.assertEqual((by["101"]["status"], by["101"]["result"]), ("done", "OK"))
        self.assertEqual((by["102"]["status"], by["102"]["result"]), ("blocked", "BLOQUEADA"))
        self.assertEqual((by["103"]["status"], by["103"]["result"]), ("failed", "FALLÓ"))
        self.assertEqual((by["104"]["status"], by["104"]["result"]), ("queued", None))
        self.assertEqual(by["102"]["after"], ["101"])
        self.assertEqual(by["101"]["account"], "main")

    def test_pending_maps_to_queued(self):
        s = build(state={"101": {"status": "pending"}})
        self.assertEqual(s["cards"][0]["status"], "queued")

    def test_attention_blocked_and_failed(self):
        att = build()["attention"]
        self.assertEqual([(a["kind"], a["card"]) for a in att], [("blocked", "102"), ("failed", "103")])
        self.assertIn("falta decision", att[0]["msg"])

    def test_attention_paused_and_quota(self):
        self.assertEqual(build(run_state="paused", state={})["attention"][0]["kind"], "paused")
        s = build(run_state={"state": "paused", "reason": "quota"}, state={})
        self.assertEqual((s["state"], s["attention"][0]["kind"]), ("paused", "quota"))

    def test_missing_fields(self):
        s = build(state=None, usage={"account": "main", "five_hour": 0.4})
        c = s["cards"][3]
        self.assertEqual((c["status"], c["attempts"], c["started"], c["seconds"], c["note"]), ("queued", 0, None, None, ""))
        self.assertEqual(c["after"], [])
        self.assertEqual(c["repos"], [])
        self.assertIsNone(c["account"])
        self.assertEqual(s["usage"], {"account": "main", "five_hour": 0.4, "seven_day": None, "resets_at": None})
        self.assertEqual(s["attention"], [])

    def test_stage_status_per_state(self):
        for rs, st in (("queued", "pending"), ("done", "done"), ("cancelled", "skipped")):
            self.assertEqual(build(run_state=rs)["stages"][0]["status"], st)

    def test_invalid_run_state_falls_back(self):
        self.assertEqual(build(run_state=None)["state"], "queued")

    def test_json_serializable(self):
        json.dumps(build(), ensure_ascii=False)


class OutcomeTest(unittest.TestCase):
    OK_CARDS = CARDS[:2]
    OK_STATE = {"101": {"status": "done"}, "102": {"status": "done"}}

    def test_legacy_call_keeps_keys(self):
        s = build()
        for k in ("schema", "queue", "project", "pid", "heartbeat", "state", "stage", "stages", "cards", "usage", "attention"):
            self.assertIn(k, s)
        self.assertEqual(s["schema"], 1)
        self.assertEqual(s["stages"], [{"name": "develop", "status": "running", "outcome": None, "notes": ""}])

    def test_develop_ok(self):
        s = build(cards=self.OK_CARDS, state=self.OK_STATE, run_state="done")
        self.assertEqual(s["stages"][0]["outcome"], "ok")
        self.assertEqual([c["stages"]["develop"]["outcome"] for c in s["cards"]], ["ok", "ok"])
        self.assertEqual(s["summary"], {"cards_total": 2, "cards_complete": 2, "result": "ok"})

    def test_failed_and_blocked_cards(self):
        s = build(run_state="done")
        by = {c["key"]: c["stages"]["develop"]["outcome"] for c in s["cards"]}
        self.assertEqual(by, {"101": "ok", "102": "bloqueada", "103": "fallida", "104": None})
        self.assertEqual(s["stages"][0]["outcome"], "fallida")
        self.assertEqual(s["summary"], {"cards_total": 4, "cards_complete": 1, "result": "incompleta"})

    def test_explicit_outcomes_notes_and_con_avisos(self):
        o = {"stages": {"develop": {"outcome": "con_avisos", "notes": "x" * 500}},
             "cards": {"101": {"develop": {"outcome": "con_avisos", "notes": "ojo"}}}}
        s = build(cards=self.OK_CARDS, state=self.OK_STATE, run_state="done", outcomes=o)
        self.assertEqual(s["stages"][0]["outcome"], "con_avisos")
        self.assertEqual(len(s["stages"][0]["notes"]), queue_status.NOTES_MAX)
        self.assertEqual(s["cards"][0]["stages"]["develop"], {"outcome": "con_avisos", "notes": "ojo"})
        self.assertEqual(s["summary"]["result"], "con_avisos")

    def test_invalid_outcome_value_becomes_none(self):
        o = {"stages": {"develop": {"outcome": "genial", "notes": 5}}, "cards": {"101": {"develop": {"outcome": 7}}}}
        s = build(cards=self.OK_CARDS, state={}, run_state="running", outcomes=o)
        self.assertIsNone(s["stages"][0]["outcome"])
        self.assertEqual(s["stages"][0]["notes"], "5")
        self.assertIsNone(s["cards"][0]["stages"]["develop"]["outcome"])
        build(outcomes="basura")
        build(outcomes={"stages": [], "cards": 3})

    def test_skipped_without_data_is_omitida(self):
        s = build(run_state="cancelled")
        self.assertEqual((s["stages"][0]["status"], s["stages"][0]["outcome"]), ("skipped", "omitida"))
        self.assertEqual(s["summary"]["result"], "incompleta")

    def test_done_without_cards_is_omitida(self):
        s = build(cards=[], state={}, run_state="done")
        self.assertEqual(s["stages"][0]["outcome"], "omitida")
        self.assertEqual(s["summary"], {"cards_total": 0, "cards_complete": 0, "result": "ok"})

    def test_summary_result_none_while_active(self):
        for rs in ("queued", "running", "paused"):
            self.assertIsNone(build(run_state=rs)["summary"]["result"])

    def test_old_status_without_outcome(self):
        old = {"stages": [{"name": "develop", "status": "done"}], "cards": [{"key": "101", "status": "done"}]}
        self.assertIsNone(queue_status.stage_outcome(old, "develop"))
        self.assertIsNone(queue_status.card_outcome(old, "101", "develop"))
        self.assertIsNone(queue_status.stage_outcome(None, "develop"))
        self.assertIsNone(queue_status.card_outcome({"cards": "x"}, "1", "develop"))
        s = build(cards=self.OK_CARDS, state=self.OK_STATE, run_state="done")
        self.assertEqual(queue_status.stage_outcome(s, "develop"), "ok")
        self.assertEqual(queue_status.card_outcome(s, "101", "develop"), "ok")

    def test_worst(self):
        self.assertIsNone(queue_status.worst([]))
        self.assertIsNone(queue_status.worst([None, "omitida"]))
        self.assertEqual(queue_status.worst(["ok", "con_avisos"]), "con_avisos")
        self.assertEqual(queue_status.worst(["bloqueada", "fallida", "ok"]), "fallida")
        self.assertEqual(queue_status.worst(["con_avisos", "bloqueada", None]), "bloqueada")

    def test_json_serializable(self):
        json.dumps(build(run_state="done"), ensure_ascii=False)


class WriteStatusTest(unittest.TestCase):
    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "q1.status.json")
            status = build()
            self.assertTrue(queue_status.write_status(path, status))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), status)
            self.assertEqual(os.listdir(os.path.dirname(path)), ["q1.status.json"])
            status["state"] = "done"
            self.assertTrue(queue_status.write_status(path, status))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["state"], "done")
            self.assertEqual(os.listdir(os.path.dirname(path)), ["q1.status.json"])

    def test_write_failure_returns_false_without_tmp(self):
        with tempfile.TemporaryDirectory() as d:
            blocker = os.path.join(d, "file")
            open(blocker, "w").close()
            self.assertFalse(queue_status.write_status(os.path.join(blocker, "x.json"), {}))
            self.assertEqual(os.listdir(d), ["file"])


if __name__ == "__main__":
    unittest.main()
