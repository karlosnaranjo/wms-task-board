import json
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import queue_accounts as qa  # noqa: E402
import queue_status  # noqa: E402

NOW = 1_800_000_000.0
SENTINEL = "sk-ant-oat01-SENTINEL-NO-DEBE-APARECER"


def accounts(*specs):
    return [{"key": k, "config_dir": "/tmp", "token_env": te, "active": act, "position": pos}
            for k, te, act, pos in specs]


THREE = accounts(("a", None, True, 1), ("b", None, True, 2), ("c", None, True, 3))


class PickAccountTest(unittest.TestCase):
    def pick(self, usage, **kw):
        a = qa.pick_account(kw.pop("accounts", THREE), usage, 0.9, NOW, **kw)
        return a["key"] if a else None

    def test_first_by_position_and_unknown_usage_is_apt(self):
        self.assertEqual(self.pick({}), "a")
        self.assertEqual(self.pick(None), "a")

    def test_three_accounts(self):
        usage = {"a": {"five_hour": 0.95, "resets_at": NOW + 600, "status": "allowed"},
                 "b": {"five_hour": 0.3, "resets_at": NOW + 600, "status": "allowed"}}
        self.assertEqual(self.pick(usage), "b")              # a pasa del umbral
        usage["b"] = {"five_hour": 0.5, "resets_at": NOW + 600, "status": "rejected"}
        self.assertEqual(self.pick(usage), "c")              # b rechazada con reinicio futuro; c desconocida
        usage["a"]["five_hour"] = 0.1
        self.assertEqual(self.pick(usage), "a")

    def test_threshold_is_exclusive_and_stale_window_is_apt(self):
        self.assertIsNone(self.pick({k: {"five_hour": 0.9} for k in "abc"}))
        old = {"five_hour": 0.99, "resets_at": NOW - 5, "status": "rejected"}
        self.assertEqual(self.pick({"a": old}), "a")         # la ventana ya se reinició

    def test_all_exhausted(self):
        usage = {k: {"five_hour": 1.0, "resets_at": NOW + 100 * (i + 1), "status": "rejected"}
                 for i, k in enumerate("abc")}
        self.assertIsNone(self.pick(usage))
        self.assertEqual(qa.wait_seconds(THREE, usage, NOW), 100 + 60)   # el reinicio más próximo
        self.assertEqual(qa.wait_seconds(THREE, {}, NOW), qa.QUOTA_DEFAULT_WAIT)

    def test_inactive_accounts_are_skipped(self):
        accs = accounts(("a", None, False, 1), ("b", None, True, 2))
        self.assertEqual(self.pick({}, accounts=accs), "b")
        self.assertIsNone(self.pick({}, accounts=accounts(("a", None, False, 1))))

    def test_account_order_overrides_position(self):
        self.assertEqual(self.pick({}, account_order=["c", "a"]), "c")
        self.assertEqual([a["key"] for a in qa.ordered(THREE, ["c", "a"])], ["c", "a", "b"])
        usage = {"c": {"five_hour": 0.99}}
        self.assertEqual(self.pick(usage, account_order=["c", "b"]), "b")

    def test_missing_token_env_is_not_apt(self):
        accs = accounts(("a", "TOKEN_A", True, 1), ("b", "TOKEN_B", True, 2))
        self.assertEqual(self.pick({}, accounts=accs, environ={"TOKEN_B": "x"}), "b")
        self.assertIsNone(self.pick({}, accounts=accs, environ={}))
        self.assertEqual(self.pick({}, accounts=accs, environ={"TOKEN_A": ""}), None)   # vacía = ausente
        self.assertEqual(qa.missing_token_vars(accs, {"TOKEN_B": "x"}), ["TOKEN_A"])   # solo nombres

    def test_mark_exhausted(self):
        usage = {}
        until = qa.mark_exhausted(usage, "a", NOW + 500, NOW)
        self.assertEqual(until, NOW + 500)
        self.assertEqual(self.pick(usage), "b")                # solo a está marcada
        until = qa.mark_exhausted(usage, "b", None, NOW)       # sin resets_at: espera por omisión
        self.assertEqual(until, NOW + qa.QUOTA_DEFAULT_WAIT)
        self.assertEqual(self.pick(usage), "c")


class ValidateAccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def acc(self, key="a", **kw):
        return {"key": key, "config_dir": self.dir, **kw}

    def test_valid(self):
        self.assertEqual(qa.validate_accounts([self.acc("a", token_env="T", active=True, position=2), self.acc("b")]), [])

    def test_errors(self):
        self.assertTrue(qa.validate_accounts([]))
        self.assertTrue(qa.validate_accounts({"key": "a"}))
        self.assertTrue(any("repetida" in e for e in qa.validate_accounts([self.acc("a"), self.acc("a")])))
        self.assertTrue(any("no existe" in e for e in
                            qa.validate_accounts([{"key": "a", "config_dir": os.path.join(self.dir, "nope")}])))
        self.assertTrue(any("config_dir" in e for e in qa.validate_accounts([{"key": "a"}])))
        self.assertTrue(any("key" in e for e in qa.validate_accounts([{"config_dir": self.dir}])))
        self.assertTrue(qa.validate_accounts([self.acc(token_env=5)]))
        self.assertTrue(qa.validate_accounts([self.acc(active="si")]))
        self.assertTrue(qa.validate_accounts([self.acc(position="x")]))

    def test_load_accounts(self):
        path = os.path.join(self.dir, "accounts.json")
        with open(path, "w") as f:
            json.dump([self.acc("b", position=5), self.acc("a", token_env="T")], f)
        accs, errs = qa.load_accounts(path)
        self.assertEqual(errs, [])
        self.assertEqual([a["key"] for a in accs], ["b", "a"])
        self.assertTrue(accs[0]["active"] and accs[1]["position"] == 1 and accs[0]["token_env"] is None)
        self.assertEqual(qa.load_accounts(os.path.join(self.dir, "missing.json"))[0], [])
        self.assertTrue(qa.load_accounts(os.path.join(self.dir, "missing.json"))[1])
        with open(path, "w") as f:
            f.write("{no json")
        self.assertTrue(qa.load_accounts(path)[1])


class TokenNeverWrittenTest(unittest.TestCase):
    def test_sentinel_not_in_state_status_or_messages(self):
        """El valor del token no entra en lo que se escribe: solo se maneja el nombre de la variable."""
        env = {"TOKEN_A": SENTINEL}
        accs = accounts(("a", "TOKEN_A", True, 1), ("b", "TOKEN_B", True, 2))
        picked = qa.pick_account(accs, {}, 0.9, NOW, environ=env)
        self.assertEqual(picked["key"], "a")
        usage = {}
        qa.mark_exhausted(usage, "a", NOW + 60, NOW)
        state = {"101": {"status": "running", "attempts": 1, "account": picked["key"], "note": "x"}}
        cards = [{"key": "101", "id": 101, "title": "A", "after": [], "repos": ["back"], "account": "a"}]
        status = queue_status.build_status("Q", cards, state, "running", 1,
                                           {"account": "a", **usage["a"]}, datetime(2026, 11, 14, 12, 0, 0))
        with tempfile.TemporaryDirectory() as d:
            sp, tp = os.path.join(d, "q.status.json"), os.path.join(d, "q.state.json")
            queue_status.write_status(sp, status)
            with open(tp, "w") as f:
                json.dump(state, f)
            msgs = qa.missing_token_vars(accs, env) + [str(qa.load_accounts(os.path.join(d, "x"))[1])]
            blob = "".join(open(p).read() for p in (sp, tp)) + " ".join(msgs) + json.dumps(picked) + json.dumps(usage)
        self.assertNotIn(SENTINEL, blob)
        self.assertIn("TOKEN_B", blob)


class ChildEnvTest(unittest.TestCase):
    def test_token_only_in_child_env(self):
        import run_queue
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ["TOKEN_A"] = SENTINEL
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "heredado"
        os.environ["CLAUDE_CONFIG_DIR"] = "/heredado"
        env = run_queue.child_env("/tmp/cfg", "TOKEN_A")
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], SENTINEL)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/tmp/cfg")
        env = run_queue.child_env("/tmp/cfg")                  # sin token_env no hereda el del padre
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        env = run_queue.child_env(None, "NO_EXISTE")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertNotIn("CLAUDE_CONFIG_DIR", env)


if __name__ == "__main__":
    unittest.main()
