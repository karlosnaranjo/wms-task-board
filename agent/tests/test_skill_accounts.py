"""Pruebas de agent/skills.py: Factory falso + agente real + un `claude` simulado (ejecutable real en el PATH)."""
import hashlib
import json
import os
import stat
import sys
import unittest
from unittest import mock

from agent.tests.test_worker import Harness, py

TOKEN = "SENTINEL-SKILL-TOKEN-5c1d9e"
CONFIG_DIR = "/tmp/claude-skill-acc-1"

# `claude` simulado: lee `scenario.json` junto a él, deja `probe.json` (hash del token, carpeta de sesión, argv) y emite
# las líneas del escenario. Nunca escribe el token en claro, salvo `echo_token` (a la salida, para probar la redacción).
FAKE_CLAUDE = """#!%(python)s
import hashlib, json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
scenario = json.load(open(os.path.join(here, "scenario.json")))
token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
probe = {"argv": sys.argv[1:], "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
         "token_sha": hashlib.sha256(token.encode()).hexdigest() if token else None}
json.dump(probe, open(os.path.join(here, "probe.json"), "w"))
if scenario.get("echo_token"):
    print("token recibido: " + token, flush=True)
for line in scenario.get("lines", []):
    print(line if isinstance(line, str) else json.dumps(line), flush=True)
sys.exit(scenario.get("exit", 0))
"""


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def rate_event(five=0.42, seven=0.1, status="allowed", resets=1893456000):
    return {"type": "rate_limit_event", "rate_limit_info": {
        "status": status, "resetsAt": resets,
        "unifiedWindows": {"five_hour": {"utilization": five}, "seven_day": {"utilization": seven}}}}


class SkillHarness(Harness):
    def __init__(self, test, scenario=None, install_claude=True, **kw):
        super().__init__(test, **kw)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.factory.accounts[0].update(token=TOKEN, configDir=CONFIG_DIR)
        if install_claude:
            path = os.path.join(self.bin, "claude")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(FAKE_CLAUDE % {"python": sys.executable})
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        with open(os.path.join(self.bin, "scenario.json"), "w", encoding="utf-8") as fh:
            json.dump(scenario or {}, fh)
        # Sin `claude` simulado, el PATH no debe traer el `claude` real de la máquina donde corre la prueba.
        base_path = os.environ.get("PATH", "/usr/bin:/bin")
        if not install_claude:
            base_path = os.pathsep.join(d for d in base_path.split(os.pathsep) if not os.access(os.path.join(d, "claude"), os.X_OK))
        patcher = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + base_path})
        patcher.start()
        test.addCleanup(patcher.stop)

    def skill_job(self, code="analyze-card"):
        return self.job(["claude", "-p", "/skill", "--model", "sonnet"], code=code)

    def probe(self):
        with open(os.path.join(self.bin, "probe.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def probed(self):
        return os.path.exists(os.path.join(self.bin, "probe.json"))

    def picks(self):
        return self.factory.calls_to("/claude-accounts/pick", "POST")

    def all_text(self, *job_ids):
        """Todo lo observable: archivos del agente y del proyecto, registros y cierres enviados, llamadas al Factory."""
        chunks = []
        for root_dir in (self.project, self.state):
            for root, _dirs, files in os.walk(root_dir):
                for name in files:
                    with open(os.path.join(root, name), "rb") as fh:
                        chunks.append(fh.read().decode("utf-8", "replace"))
        for job_id in job_ids:
            chunks += self.messages(job_id)
            chunks.append(json.dumps(self.factory.job(job_id)))
        chunks.append(json.dumps([c for c in self.factory.calls if "claude-accounts/pick" not in c["path"]]))
        return "\n".join(chunks)


class SkillAccountsTest(unittest.TestCase):
    def test_skill_process_gets_account_env(self):
        h = SkillHarness(self, {"lines": ["RESULTADO: OK"]}).start()
        job_id = h.skill_job()
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded", job["errorMessage"])
        probe = h.probe()
        self.assertEqual(probe["token_sha"], sha(TOKEN))
        self.assertEqual(probe["config_dir"], CONFIG_DIR)
        self.assertEqual(probe["argv"][:2], ["-p", "/skill"])
        picks = h.picks()
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0]["body"].get("purpose"), "analyze-card")

    def test_model_from_argv_goes_to_pick(self):
        h = SkillHarness(self, {"lines": ["RESULTADO: OK"]}).start()
        self.assertEqual(h.done(h.skill_job())["status"], "succeeded")
        self.assertEqual(h.picks()[0]["body"].get("model"), "sonnet")

    def test_model_from_payload_when_no_flag(self):
        from agent import skills
        self.assertEqual(skills._job_model(["claude", "-p", "/skill"], {"model": "opus"}), "opus")
        self.assertEqual(skills._job_model(["claude", "--model", "haiku"], {"model": "opus"}), "haiku")
        self.assertIsNone(skills._job_model(["claude", "--model", "x y"], {}))
        self.assertIsNone(skills._job_model(["claude"], {}))

    def test_no_account_fails_with_reason_and_does_not_launch(self):
        h = SkillHarness(self, {"lines": ["no debería correr"]}).start()
        h.factory.accounts.clear()
        job = h.done(h.skill_job())
        self.assertEqual(job["status"], "failed")
        self.assertIn("none_active", job["errorMessage"])
        self.assertFalse(h.probed())
        self.assertEqual(h.factory.usage_reports, [])

    def test_usage_reported_from_last_rate_limit_event(self):
        lines = ["no es json", rate_event(0.2, 0.05), rate_event(0.42, 0.1, resets=1893456000), "{roto"]
        h = SkillHarness(self, {"lines": lines}).start()
        job = h.done(h.skill_job())
        self.assertEqual(job["status"], "succeeded")
        self.assertTrue(h.factory.wait_for(lambda: h.factory.usage_reports, 5))
        reports = h.factory.usage_reports
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["accountId"], "acc-1")
        self.assertEqual(reports[0]["fiveHour"], 0.42)
        self.assertEqual(reports[0]["sevenDay"], 0.1)
        self.assertEqual(reports[0]["resetsAt"], "2030-01-01T00:00:00Z")
        self.assertEqual(h.factory.limit_hits, [])

    def test_no_rate_limit_event_reports_nothing(self):
        h = SkillHarness(self, {"lines": ["hola"]}).start()
        self.assertEqual(h.done(h.skill_job())["status"], "succeeded")
        self.assertEqual(h.factory.usage_reports, [])
        self.assertEqual(h.factory.limit_hits, [])

    def test_limit_hit_on_rejected_rate_limit_event(self):
        h = SkillHarness(self, {"lines": [rate_event(0.99, 0.3, status="rejected")], "exit": 1}).start()
        job = h.done(h.skill_job())
        self.assertEqual(job["status"], "failed")
        self.assertTrue(h.factory.wait_for(lambda: h.factory.limit_hits, 5))
        self.assertEqual(h.factory.limit_hits[0]["accountId"], "acc-1")
        self.assertEqual(h.factory.limit_hits[0]["resetsAt"], "2030-01-01T00:00:00Z")
        self.assertEqual(len(h.factory.usage_reports), 1)

    def test_limit_hit_on_limit_message(self):
        message = {"type": "assistant", "message": {"model": "<synthetic>", "content": [
            {"type": "text", "text": "You've hit your 5-hour limit"}]}}
        h = SkillHarness(self, {"lines": [message], "exit": 1}).start()
        h.done(h.skill_job())
        self.assertTrue(h.factory.wait_for(lambda: h.factory.limit_hits, 5))
        self.assertIsNone(h.factory.limit_hits[0].get("resetsAt"))
        self.assertEqual(h.factory.usage_reports, [])

    def test_script_process_uses_no_account(self):
        h = SkillHarness(self, {"lines": [rate_event()]}).start()
        job = h.done(h.job(py("import os; print('token' in ' '.join(k.lower() for k in os.environ if 'CLAUDE' in k))")))
        self.assertEqual(job["status"], "succeeded")
        self.assertEqual(h.messages(job["id"]), ["False"])
        self.assertEqual(h.picks(), [])
        self.assertFalse(h.probed())
        self.assertEqual(h.factory.usage_reports, [])

    def test_claude_missing_fails_without_paths_or_picking(self):
        h = SkillHarness(self, install_claude=False).start()
        job = h.done(h.skill_job())
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["errorMessage"], "claude no encontrado")
        self.assertNotIn(h.tmp, job["errorMessage"])
        self.assertEqual(h.picks(), [])

    def test_token_sentinel_never_leaks(self):
        h = SkillHarness(self, {"echo_token": True, "lines": [rate_event()]}).start()
        job_id = h.skill_job()
        job = h.done(job_id)
        self.assertEqual(job["status"], "succeeded")
        self.assertTrue(h.factory.wait_for(lambda: h.factory.usage_reports, 5))
        self.assertEqual(h.probe()["token_sha"], sha(TOKEN))
        self.assertTrue(any("token recibido: " in m for m in h.messages(job_id)))  # la línea sí llegó, redactada
        self.assertNotIn(TOKEN, h.all_text(job_id))
        self.assertNotIn(TOKEN, job["result"]["detail"])


if __name__ == "__main__":
    unittest.main()
