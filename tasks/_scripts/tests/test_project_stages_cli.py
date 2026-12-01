"""`kanban_api.py profile stages|branches`: sin token ni red, con y sin perfil."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".claude", "skills",
                                   "kanban-orchestrator", "scripts", "kanban_api.py"))
STAGES = ["backlog", "sprint", "en_desarrollo", "por_probar", "pruebas_erroneas",
          "pruebas_ok", "liberado", "archivado"]


def run(profile_path, *args):
    env = dict(os.environ, KANBAN_PROFILE=profile_path, KANBAN_CONFIG=os.path.join(tempfile.gettempdir(), "no-existe.json"))
    return subprocess.run([sys.executable, API, "profile", *args], env=env, capture_output=True, text=True, timeout=30)


class ProfileCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _profile(self, data):
        path = os.path.join(self.tmp.name, "p.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return path

    def test_with_profile(self):
        path = self._profile({"branches": {"integration": "test", "main": "master"},
                              "stages": {"used": ["backlog", "liberado"], "names": {"backlog": "Ideas"}}})
        r = run(path, "stages")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["backlog\tIdeas", "liberado\tliberado"])
        r = run(path, "branches")
        self.assertEqual(r.stdout.splitlines(), ["main=master", "integration=test"])

    def test_without_profile(self):
        path = os.path.join(self.tmp.name, "missing.json")
        r = run(path, "stages")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([l.split("\t")[0] for l in r.stdout.splitlines()], STAGES)
        r = run(path, "branches")
        self.assertEqual(r.stdout.splitlines(), ["main=main", "integration=develop"])

    def test_unreadable_profile(self):
        path = os.path.join(self.tmp.name, "bad.json")
        with open(path, "w") as f:
            f.write("{")
        self.assertEqual(run(path, "branches").returncode, 2)


if __name__ == "__main__":
    unittest.main()
