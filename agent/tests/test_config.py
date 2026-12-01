import json
import os
import tempfile
import unittest

from agent.config import ConfigError, load_config, parse_config

TOKEN = "fag_SENTINEL-secret-123"


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = os.path.join(self.tmp.name, "ws")
        os.mkdir(self.ws)
        self.env = {"FACTORY_AGENT_TOKEN": TOKEN}

    def data(self, **extra):
        base = {"factoryUrl": "https://factory.example.com/", "workspaces": {"p1": {"path": self.ws}}}
        base.update(extra)
        return base

    def assert_error(self, data, field, env=None):
        with self.assertRaises(ConfigError) as ctx:
            parse_config(data, self.env if env is None else env)
        self.assertEqual(ctx.exception.field, field)
        self.assertNotIn(TOKEN, str(ctx.exception))
        return ctx.exception

    def test_valid_defaults(self):
        cfg = parse_config(self.data(), self.env)
        self.assertEqual(cfg.factory_url, "https://factory.example.com")
        self.assertEqual((cfg.poll_seconds, cfg.max_concurrent, cfg.heavy_slots), (5, 3, 2))
        self.assertEqual((cfg.limits.memory_mb, cfg.limits.cpu_percent, cfg.limits.tasks), (6144, 400, 2048))
        self.assertEqual(cfg.heavy_process_codes, ("deploy_to_test", "update_tenant", "qa_with_ai"))
        self.assertEqual(cfg.ssh_allowed_fingerprints, ())
        self.assertEqual(cfg.workspaces["p1"].runner_features, ())
        self.assertEqual(cfg.state_dir, os.path.expanduser("~/.cache/factory-agent"))
        self.assertEqual(cfg.token, TOKEN)
        self.assertNotIn(TOKEN, repr(cfg))

    def test_valid_custom(self):
        cfg = parse_config(self.data(
            pollSeconds=1.5, maxConcurrent=1, stateDir=self.tmp.name, heavySlots=0, limits={"memoryMb": 100},
            sshAllowedFingerprints=["SHA256:abc"], heavyProcessCodes=["x"],
            workspaces={"p1": {"path": self.ws, "runnerFeatures": ["accounts", "status"]}}), self.env)
        self.assertEqual((cfg.poll_seconds, cfg.max_concurrent, cfg.heavy_slots), (1.5, 1, 0))
        self.assertEqual((cfg.limits.memory_mb, cfg.limits.cpu_percent), (100, 400))
        self.assertEqual(cfg.workspaces["p1"].runner_features, ("accounts", "status"))
        self.assertEqual(cfg.ssh_allowed_fingerprints, ("SHA256:abc",))

    def test_default_model(self):
        self.assertEqual(parse_config(self.data(), self.env).default_model, "sonnet")
        self.assertEqual(parse_config(self.data(defaultModel="opus"), self.env).default_model, "opus")
        for bad in ("", "a b", 5, "x" * 65):
            self.assert_error(self.data(defaultModel=bad), "defaultModel")

    def test_http_only_for_localhost(self):
        self.assertEqual(parse_config(self.data(factoryUrl="http://localhost:3100"), self.env).factory_url,
                         "http://localhost:3100")
        self.assert_error(self.data(factoryUrl="http://factory.example.com"), "factoryUrl")
        self.assert_error(self.data(factoryUrl="ftp://x"), "factoryUrl")
        self.assert_error({"workspaces": {"p1": {"path": self.ws}}}, "factoryUrl")

    def test_token_missing_or_wrong_prefix(self):
        self.assert_error(self.data(), "FACTORY_AGENT_TOKEN", env={})
        err = self.assert_error(self.data(), "FACTORY_AGENT_TOKEN", env={"FACTORY_AGENT_TOKEN": "bad_SENTINEL-xyz"})
        self.assertNotIn("SENTINEL-xyz", str(err))

    def test_token_not_accepted_in_file(self):
        err = self.assert_error(self.data(token=TOKEN), "token")
        self.assertNotIn(TOKEN, str(err))

    def test_invalid_fields(self):
        self.assert_error(self.data(pollSeconds=0), "pollSeconds")
        self.assert_error(self.data(pollSeconds="5"), "pollSeconds")
        self.assert_error(self.data(maxConcurrent=0), "maxConcurrent")
        self.assert_error(self.data(maxConcurrent=True), "maxConcurrent")
        self.assert_error(self.data(heavySlots=-1), "heavySlots")
        self.assert_error(self.data(limits={"tasks": "x"}), "limits.tasks")
        self.assert_error(self.data(limits={"foo": 1}), "limits.foo")
        self.assert_error(self.data(stateDir="relativo"), "stateDir")
        self.assert_error(self.data(heavyProcessCodes="x"), "heavyProcessCodes")
        self.assert_error(self.data(sshAllowedFingerprints=[1]), "sshAllowedFingerprints")

    def test_invalid_workspaces(self):
        self.assert_error(self.data(workspaces={}), "workspaces")
        self.assert_error(self.data(workspaces={"p1": "x"}), "workspaces.p1")
        self.assert_error(self.data(workspaces={"p1": {"path": "rel/dir"}}), "workspaces.p1.path")
        self.assert_error(self.data(workspaces={"p1": {"path": os.path.join(self.ws, "nope")}}), "workspaces.p1.path")
        self.assert_error(self.data(workspaces={"p1": {"path": self.ws, "runnerFeatures": ["zzz"]}}),
                          "workspaces.p1.runnerFeatures")

    def test_load_from_argument_env_and_missing(self):
        path = os.path.join(self.tmp.name, "agent.json")
        with open(path, "w") as fh:
            json.dump(self.data(), fh)
        self.assertEqual(load_config(path, self.env).max_concurrent, 3)
        env = dict(self.env, FACTORY_AGENT_CONFIG=path)
        self.assertEqual(load_config(None, env).max_concurrent, 3)
        with self.assertRaises(ConfigError) as ctx:
            load_config(os.path.join(self.tmp.name, "nada.json"), self.env)
        self.assertEqual(ctx.exception.field, "(archivo)")
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w") as fh:
            fh.write("{ no json")
        with self.assertRaises(ConfigError):
            load_config(bad, self.env)


if __name__ == "__main__":
    unittest.main()
