"""Pruebas de agent/accounts.py contra el Factory falso."""
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from agent import accounts
from agent.api import ApiClient
from agent.logsafe import Redactor
from agent.tests.fake_factory import FakeFactory

TOKEN = "SENTINEL-TOKEN-acc-1f2e3d"


def make_accounts(n):
    return [{"id": f"acc-{i}", "name": f"Cuenta {i}", "configDir": f"/tmp/claude-acc-{i}", "token": f"{TOKEN}-{i}",
             "fiveHourUsed": 0.1, "sevenDayUsed": 0.1, "usageResetsAt": None} for i in range(1, n + 1)]


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.factory = FakeFactory(token="agent-token").start()
        self.addCleanup(self.factory.stop)
        self.redactor = Redactor()
        self.api = ApiClient(self.factory.url, "agent-token", redactor=self.redactor, retries=0, timeout=5)

    def pick_bodies(self):
        return [c["body"] for c in self.factory.calls_to("/claude-accounts/pick", "POST")]

    def test_pick_all_enumerates_with_exclude_ids(self):
        self.factory.accounts = make_accounts(3)
        picked = accounts.pick_all(self.api, "queue")
        self.assertEqual([a["id"] for a in picked.accounts], ["acc-1", "acc-2", "acc-3"])
        self.assertEqual(picked.reason, "none_active")
        bodies = self.pick_bodies()
        self.assertEqual(len(bodies), 4)
        self.assertEqual([b.get("excludeIds") for b in bodies],
                         [None, ["acc-1"], ["acc-1", "acc-2"], ["acc-1", "acc-2", "acc-3"]])
        self.assertTrue(all(b["purpose"] == "queue" for b in bodies))

    def test_pick_all_without_accounts_keeps_reason(self):
        self.factory.accounts = []
        picked = accounts.pick_all(self.api, "queue")
        self.assertEqual(picked.accounts, [])
        self.assertIsNone(picked.account)
        self.assertEqual(picked.reason, "none_active")

    def test_pick_one_returns_first(self):
        self.factory.accounts = make_accounts(2)
        picked = accounts.pick_one(self.api, "skill")
        self.assertEqual(picked.account["id"], "acc-1")
        self.assertEqual(len(self.pick_bodies()), 1)
        again = accounts.pick_one(self.api, "skill", exclude_ids=["acc-1"])
        self.assertEqual(again.account["id"], "acc-2")

    def test_tokens_are_registered_in_the_redactor(self):
        self.factory.accounts = make_accounts(2)
        accounts.pick_all(self.api, "queue")
        text = self.redactor.clean(f"a {TOKEN}-1 b {TOKEN}-2")
        self.assertNotIn(TOKEN, text)

    def test_env_for_one_account(self):
        env = accounts.env_for(make_accounts(1)[0])
        self.assertEqual(env, {"CLAUDE_CONFIG_DIR": "/tmp/claude-acc-1", "CLAUDE_CODE_OAUTH_TOKEN": f"{TOKEN}-1"})

    def test_model_goes_in_body_only_when_valid(self):
        self.factory.accounts = make_accounts(2)
        accounts.pick_one(self.api, "skill")
        accounts.pick_one(self.api, "skill", model="opus")
        accounts.pick_one(self.api, "skill", model="mal modelo; rm")
        bodies = self.pick_bodies()
        self.assertNotIn("model", bodies[0])
        self.assertEqual(bodies[1]["model"], "opus")
        self.assertNotIn("model", bodies[2])
        accounts.pick_all(self.api, "queue", model="sonnet")
        self.assertTrue(all(b["model"] == "sonnet" for b in self.pick_bodies()[3:]))

    def test_env_for_api_key_account(self):
        acc = dict(make_accounts(1)[0], authType="api_key")
        env = accounts.env_for(acc)
        self.assertEqual(env, {"CLAUDE_CONFIG_DIR": "/tmp/claude-acc-1", "ANTHROPIC_API_KEY": f"{TOKEN}-1"})
        sub_env = accounts.env_for(dict(acc, authType="subscription"))
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", sub_env)
        self.assertNotIn("ANTHROPIC_API_KEY", sub_env)

    def temp_home(self):
        root = tempfile.mkdtemp(prefix="agent-home-")
        self.addCleanup(shutil.rmtree, root)
        home = os.path.join(root, "home")
        os.mkdir(home)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        return root, home

    def test_env_for_creates_the_missing_config_dir_in_home(self):
        _, home = self.temp_home()
        env = accounts.env_for({"configDir": "~/.claude-new", "token": TOKEN})
        path = os.path.join(home, ".claude-new")
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700)

    def test_prepare_config_dir_keeps_an_existing_dir_untouched(self):
        _, home = self.temp_home()
        path = os.path.join(home, ".claude")
        os.mkdir(path)
        os.chmod(path, 0o750)
        self.assertEqual(accounts.prepare_config_dir("~/.claude"), path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o750)

    def test_prepare_config_dir_creates_nothing_outside_home(self):
        root, home = self.temp_home()
        outside = os.path.join(root, "outside")
        os.symlink(root, os.path.join(home, "link"))
        self.assertEqual(accounts.prepare_config_dir(outside), outside)
        accounts.prepare_config_dir("~/link/outside")
        self.assertFalse(os.path.exists(outside))

    def test_prepare_config_dir_ignores_a_creation_error(self):
        _, home = self.temp_home()
        open(os.path.join(home, "file"), "w").close()
        self.assertEqual(accounts.prepare_config_dir("~/file/sub"), os.path.join(home, "file", "sub"))

    def test_pick_all_does_not_loop_if_server_ignores_exclusion(self):
        class Stubborn:
            redactor = Redactor()
            calls = 0

            def pick_account(self, exclude_ids=None, purpose=None):
                Stubborn.calls += 1
                return {"account": {"id": "acc-1", "token": "t", "configDir": "/x"}}

        picked = accounts.pick_all(Stubborn(), "queue")
        self.assertEqual(len(picked.accounts), 1)
        self.assertEqual(Stubborn.calls, 2)


if __name__ == "__main__":
    unittest.main()
