"""Lector de etapas y ramas del perfil (`project_stages`)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts"))
sys.path.insert(0, SCRIPTS)
import project_stages as ps  # noqa: E402
from project_profile import STAGE_KEYS  # noqa: E402

CLI = os.path.join(SCRIPTS, "project_stages.py")
PROFILE = {"branches": {"integration": "test", "main": "master"},
           "stages": {"used": ["backlog", "en_desarrollo", "liberado"], "names": {"backlog": "Ideas"}}}


class FuncTests(unittest.TestCase):
    def test_defaults(self):
        for p in (None, {}):
            self.assertEqual(ps.integration_branch(p), "develop")
            self.assertEqual(ps.main_branch(p), "main")
            self.assertEqual(ps.used_stages(p), list(STAGE_KEYS))
            self.assertEqual(ps.stage_name(p, "sprint"), "sprint")

    def test_profile_values(self):
        self.assertEqual(ps.integration_branch(PROFILE), "test")
        self.assertEqual(ps.main_branch(PROFILE), "master")
        self.assertEqual(ps.used_stages(PROFILE), ["backlog", "en_desarrollo", "liberado"])
        self.assertEqual(ps.stage_name(PROFILE, "backlog"), "Ideas")
        self.assertEqual(ps.stage_name(PROFILE, "liberado"), "liberado")


class CliTests(unittest.TestCase):
    def run_cli(self, arg, content=None):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "profile.json")
            if content is not None:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
            env = dict(os.environ, KANBAN_PROFILE=path)
            return subprocess.run([sys.executable, CLI, arg], env=env, capture_output=True, text=True, timeout=30)

    def test_cli_without_profile(self):
        self.assertEqual(self.run_cli("integration-branch").stdout.strip(), "develop")
        self.assertEqual(self.run_cli("main-branch").stdout.strip(), "main")
        self.assertEqual(len(self.run_cli("stages").stdout.strip().splitlines()), 8)

    def test_cli_with_profile(self):
        c = json.dumps(PROFILE)
        self.assertEqual(self.run_cli("integration-branch", c).stdout.strip(), "test")
        self.assertEqual(self.run_cli("stages", c).stdout.splitlines(),
                         ["backlog\tIdeas", "en_desarrollo\ten_desarrollo", "liberado\tliberado"])

    def test_cli_unreadable(self):
        r = self.run_cli("stages", "{no json")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.strip())


if __name__ == "__main__":
    unittest.main()
