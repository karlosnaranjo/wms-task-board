import importlib.util
import io
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                       ".claude", "skills", "kanban-orchestrator", "scripts", "engine_sync.py")
_spec = importlib.util.spec_from_file_location("engine_sync", _SCRIPT)
es = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(es)

MANIFEST = {"schema_version": 1, "engine_version": "2.0.0",
            "include": ["eng/**"], "exclude": [], "project_owned": ["proj/**"]}


def write(root, rel, text, mode=None):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    if mode:
        os.chmod(path, mode)


def read(root, rel):
    with open(os.path.join(root, rel)) as fh:
        return fh.read()


class EngineSyncTest(unittest.TestCase):
    def setUp(self):
        self.src = tempfile.mkdtemp(prefix="engs-src-")
        self.dst = tempfile.mkdtemp(prefix="engs-dst-")
        self.addCleanup(shutil.rmtree, self.src, True)
        self.addCleanup(shutil.rmtree, self.dst, True)
        write(self.src, "engine-manifest.json", json.dumps(MANIFEST))
        write(self.src, "eng/a.txt", "A1")
        write(self.src, "eng/run.sh", "#!/bin/sh\n", 0o755)
        write(self.dst, "engine-manifest.json", json.dumps(MANIFEST))
        write(self.dst, "proj/mine.txt", "mio")

    def cli(self, *args, source=True):
        pre = ["--root", self.dst] + (["--source", self.src] if source else [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = es.main(pre + list(args))
        return code, out.getvalue(), err.getvalue()

    def test_status_diff_and_clean(self):
        code, out, _ = self.cli("status")
        self.assertEqual(code, 1)
        self.assertIn("ADDED eng/a.txt", out)
        self.cli("sync", "--apply")
        code, out, _ = self.cli("status")
        self.assertEqual((code, out.count("OK ")), (0, 2))
        write(self.src, "eng/a.txt", "A2")
        code, out, _ = self.cli("status")
        self.assertEqual(code, 1)
        self.assertIn("CHANGED eng/a.txt", out)

    def test_dry_run_writes_nothing(self):
        code, out, _ = self.cli("sync")
        self.assertEqual(code, 0)
        self.assertIn("WOULD_COPY eng/a.txt", out)
        self.assertFalse(os.path.exists(os.path.join(self.dst, "eng")))
        self.assertFalse(os.path.exists(os.path.join(self.dst, es.LOCK)))

    def test_apply_copies_and_locks(self):
        code, out, _ = self.cli("sync", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("COPIED eng/a.txt", out)
        self.assertEqual(read(self.dst, "eng/a.txt"), "A1")
        self.assertTrue(os.access(os.path.join(self.dst, "eng/run.sh"), os.X_OK))
        lock = json.loads(read(self.dst, es.LOCK))
        self.assertEqual(lock["engine_version"], "2.0.0")
        self.assertEqual(set(lock["files"]), {"eng/a.txt", "eng/run.sh"})
        self.assertEqual(read(self.dst, "proj/mine.txt"), "mio")
        # sin --source usa el guardado
        code, _, _ = self.cli("status", source=False)
        self.assertEqual(code, 0)

    def test_local_edit_protected_and_force(self):
        self.cli("sync", "--apply")
        write(self.dst, "eng/a.txt", "editado")
        write(self.src, "eng/a.txt", "A2")
        code, out, _ = self.cli("sync", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("SKIPPED_LOCAL_EDIT eng/a.txt", out)
        self.assertEqual(read(self.dst, "eng/a.txt"), "editado")
        code, out, _ = self.cli("status")
        self.assertIn("LOCAL_EDIT eng/a.txt", out)
        code, _, _ = self.cli("sync", "--apply", "--force")
        self.assertEqual(code, 0)
        self.assertEqual(read(self.dst, "eng/a.txt"), "A2")

    def test_prune_only_registered(self):
        self.cli("sync", "--apply")
        write(self.dst, "eng/extra.txt", "propio")
        os.remove(os.path.join(self.src, "eng/a.txt"))
        code, out, _ = self.cli("sync", "--apply")
        self.assertTrue(os.path.exists(os.path.join(self.dst, "eng/a.txt")))
        code, out, _ = self.cli("sync", "--apply", "--prune")
        self.assertIn("PRUNED eng/a.txt", out)
        self.assertFalse(os.path.exists(os.path.join(self.dst, "eng/a.txt")))
        self.assertEqual(read(self.dst, "eng/extra.txt"), "propio")
        self.assertEqual(read(self.dst, "proj/mine.txt"), "mio")

    def test_lock_command_adopts_existing(self):
        write(self.dst, "eng/a.txt", "A1")
        code, _, _ = self.cli("lock")
        self.assertEqual(code, 0)
        lock = json.loads(read(self.dst, es.LOCK))
        self.assertEqual(list(lock["files"]), ["eng/a.txt"])
        self.assertEqual(read(self.dst, "eng/a.txt"), "A1")

    def test_git_source(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        for cmd in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", self.src] + cmd, check=True, env=env, capture_output=True)
        url = "file://" + self.src
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = es.main(["--root", self.dst, "--source", url, "sync", "--apply"])
        self.assertEqual(code, 0)
        self.assertEqual(read(self.dst, "eng/a.txt"), "A1")
        self.assertEqual(json.loads(read(self.dst, es.LOCK))["source"], url)

    def test_redact_and_invalid_source(self):
        self.assertEqual(es.redact("https://u:tok@host/r.git"), "https://host/r.git")
        empty = tempfile.mkdtemp(prefix="engs-empty-")
        self.addCleanup(shutil.rmtree, empty, True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = es.main(["--root", self.dst, "--source", empty, "status"])
        self.assertEqual(code, 2)
        self.assertIn("manifiesto", err.getvalue())
        code, _, _ = self.cli("status", source=False)
        self.assertEqual(code, 2)

    def test_unsafe_paths_rejected(self):
        for bad in ("../x", "/etc/passwd"):
            with self.assertRaises(es.SyncError):
                es._safe_rel(bad)


if __name__ == "__main__":
    unittest.main()
