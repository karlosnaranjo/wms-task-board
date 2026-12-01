"""Perfil por proyecto: lectura, validación y config efectiva."""
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "..", ".claude", "skills", "kanban-orchestrator", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
import project_profile as pp  # noqa: E402

BASE = {"schema_version": 1, "project": {"key": "demo"}}


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        os.environ.pop(pp.ENV_VAR, None)
        self.addCleanup(env.stop)

    def write(self, text):
        with open(os.path.join(self.tmp.name, pp.PROFILE_FILE), "w", encoding="utf-8") as f:
            f.write(text)

    def test_missing_file_returns_none(self):
        self.assertIsNone(pp.load_profile(self.tmp.name))

    def test_broken_json_raises(self):
        self.write("{no json")
        with self.assertRaises(pp.ProfileError):
            pp.load_profile(self.tmp.name)

    def test_valid_file_loads(self):
        self.write(json.dumps(BASE))
        self.assertEqual(pp.load_profile(self.tmp.name), BASE)

    def test_env_override(self):
        path = os.path.join(self.tmp.name, "otro.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(BASE, f)
        os.environ[pp.ENV_VAR] = path
        self.assertEqual(pp.load_profile("/no/existe"), BASE)


class ValidateTests(unittest.TestCase):
    def errs(self, **extra):
        return pp.validate_profile(dict(BASE, **extra))

    def test_minimal_is_valid(self):
        self.assertEqual(self.errs(), [])

    def test_required_fields(self):
        errors = pp.validate_profile({})
        self.assertTrue(any(e.startswith("schema_version:") for e in errors))
        self.assertTrue(any(e.startswith("project.key:") for e in errors))

    def test_paths_in_errors(self):
        errors = self.errs(branches={"main": ""}, release={"version_mode": "x"},
                           environments={"test": {"server": 3}, "production": None})
        self.assertTrue(any(e.startswith("branches.main:") for e in errors))
        self.assertTrue(any(e.startswith("release.version_mode:") for e in errors))
        self.assertTrue(any(e.startswith("environments.test.server:") for e in errors))
        self.assertFalse(any("production" in e for e in errors))

    def test_unknown_keys(self):
        errors = self.errs(foo=1, branches={"zzz": "a"}, extra={"libre": 1}, stack={"rules": ["a"], "bad": 1})
        self.assertIn("foo: clave desconocida", errors)
        self.assertIn("branches.zzz: clave desconocida", errors)
        self.assertIn("stack.bad: clave desconocida", errors)
        self.assertFalse(any(e.startswith("extra") for e in errors))

    def test_stages_and_connector(self):
        errors = self.errs(stages={"used": ["backlog", "nope"], "names": {"sprint": "S", "x": "y"}},
                           board={"connector": "ftp"})
        self.assertTrue(any(e.startswith("stages.used[1]:") for e in errors))
        self.assertTrue(any(e.startswith("stages.names.x:") for e in errors))
        self.assertTrue(any(e.startswith("board.connector:") for e in errors))

    def test_non_object(self):
        self.assertEqual(len(pp.validate_profile([])), 1)


class EffectiveConfigTests(unittest.TestCase):
    CFG = {"board_id": 2, "columns": {"a": 1}, "tags": {"t": 1}, "token": "secreto",
           "liberar_version": {"main_branch": "main", "develop_branch": "develop", "tag_prefix": "v"}}

    def test_none_and_empty_profile_identical(self):
        self.assertEqual(pp.effective_config(self.CFG, None), self.CFG)
        self.assertEqual(pp.effective_config(self.CFG, dict(BASE)), self.CFG)

    def test_partial_profile_changes_only_declared(self):
        cfg = copy.deepcopy(self.CFG)
        profile = dict(BASE, branches={"main": "master"}, board={"connector": "files", "files": {"dir": "tab"}})
        out = pp.effective_config(cfg, profile)
        self.assertEqual(cfg, self.CFG)  # no muta el original
        self.assertEqual(out["liberar_version"], {"main_branch": "master", "develop_branch": "develop", "tag_prefix": "v"})
        self.assertEqual(out["board_connector"], "files")
        self.assertEqual(out["board_files"], {"dir": "tab"})
        self.assertEqual(out["board_id"], 2)
        self.assertEqual(out["token"], "secreto")

    def test_admin_and_release_mapping(self):
        profile = dict(BASE, board={"admin": {"board_id": 9, "columns": {"x": 1}, "tags": {}}},
                       branches={"integration": "dev"}, release={"tag_prefix": "r"},
                       extra={"token": "no"}, stack={"test_command": "make"})
        out = pp.effective_config(self.CFG, profile)
        self.assertEqual((out["board_id"], out["columns"], out["tags"]), (9, {"x": 1}, {}))
        self.assertEqual(out["liberar_version"]["develop_branch"], "dev")
        self.assertEqual(out["liberar_version"]["tag_prefix"], "r")
        self.assertNotIn("extra", out)
        self.assertNotIn("stack", out)


if __name__ == "__main__":
    unittest.main()
