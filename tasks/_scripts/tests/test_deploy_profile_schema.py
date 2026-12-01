"""Esquema de environments.<env>.{ssh,deployable_repos,checks} del perfil."""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import project_profile as pp  # noqa: E402

FULL_ENV = {
    "server": "qa", "deploy_command": "x",
    "ssh": {"host": "h", "user": "u", "ssh_key": "~/.ssh/k", "remote_path": "/srv"},
    "deployable_repos": {"back": {"server_dir": "back", "runtime_source": True}, "front": {"server_dir": "front"}},
    "checks": ["curl -f http://x"],
}


def profile(test):
    return {"schema_version": 1, "project": {"key": "demo"}, "environments": {"test": test}}


class DeployProfileSchemaTest(unittest.TestCase):
    def test_full_valid_both_envs(self):
        p = profile(copy.deepcopy(FULL_ENV))
        p["environments"]["production"] = copy.deepcopy(FULL_ENV)
        self.assertEqual(pp.validate_profile(p), [])

    def test_missing_ssh_host(self):
        env = copy.deepcopy(FULL_ENV)
        del env["ssh"]["host"]
        errs = pp.validate_profile(profile(env))
        self.assertTrue(any(e.startswith("environments.test.ssh.host:") for e in errs), errs)

    def test_empty_deployable_repos(self):
        errs = pp.validate_profile(profile({"deployable_repos": {}}))
        self.assertTrue(any(e.startswith("environments.test.deployable_repos:") for e in errs), errs)

    def test_repo_without_server_dir(self):
        errs = pp.validate_profile(profile({"deployable_repos": {"back": {}}}))
        self.assertTrue(any("deployable_repos.back.server_dir" in e for e in errs), errs)

    def test_empty_check(self):
        errs = pp.validate_profile(profile({"checks": ["ok", ""]}))
        self.assertTrue(any(e.startswith("environments.test.checks[1]:") for e in errs), errs)

    def test_current_profiles_valid(self):
        self.assertEqual(pp.validate_profile(profile(None)), [])
        self.assertEqual(pp.validate_profile(profile({"server": "s", "deploy_command": "d"})), [])


if __name__ == "__main__":
    unittest.main()
