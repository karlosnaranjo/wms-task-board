"""Los perfiles de Factory, Enpiso y ONCE validan y el de Factory no altera la config más allá de lo declarado."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, ".claude", "skills", "kanban-orchestrator", "scripts"))
import project_profile as pp  # noqa: E402

PROFILES = ("project-profile.json", "docs/perfiles/enpiso.json", "docs/perfiles/once.json")


def _load(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


def _flat(obj, prefix=""):
    if isinstance(obj, dict) and obj:
        out = {}
        for k, v in obj.items():
            out.update(_flat(v, f"{prefix}.{k}" if prefix else k))
        return out
    return {prefix: obj}


class ProfileEquivalenceTests(unittest.TestCase):
    def test_profiles_validate(self):
        for rel in PROFILES:
            with self.subTest(rel=rel):
                self.assertEqual(pp.validate_profile(_load(rel)), [])

    def test_profiles_have_no_secrets(self):
        for rel in PROFILES:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                text = f.read().lower()
            self.assertNotIn("token", text)
            self.assertNotIn("password", text)

    def test_factory_profile_only_changes_declared(self):
        cfg = _load("config.example.json")
        prof = _load("project-profile.json")
        eff = pp.effective_config(cfg, prof)
        declared = {"board_connector", "board_id", "liberar_version.main_branch",
                    "liberar_version.develop_branch", "liberar_version.tag_prefix"}
        declared |= {f"columns.{k}" for k in prof["board"]["admin"]["columns"]}
        declared |= {f"tags.{k}" for k in prof["board"]["admin"]["tags"]}
        # `columns` y `tags` se sustituyen enteros (contrato de effective_config): solo se pierde su `_comment`.
        before, after = _flat(cfg), _flat(eff)
        before = {k: v for k, v in before.items() if k not in ("columns._comment", "tags._comment")}
        for k, v in before.items():
            self.assertIn(k, after, k)
            if k not in declared:
                self.assertEqual(after[k], v, k)
        for k in after:
            self.assertTrue(k in before or k in declared, f"clave nueva no declarada: {k}")

    def test_factory_ids_match_profile(self):
        prof = _load("project-profile.json")["board"]["admin"]
        eff = pp.effective_config(_load("config.example.json"), _load("project-profile.json"))
        self.assertEqual(eff["board_id"], prof["board_id"])
        for k, v in prof["columns"].items():
            self.assertEqual(eff["columns"][k], v)
        for k, v in prof["tags"].items():
            self.assertEqual(eff["tags"][k], v)
        self.assertEqual(eff["liberar_version"]["main_branch"], "main")
        self.assertEqual(eff["liberar_version"]["tag_prefix"], "v")


if __name__ == "__main__":
    unittest.main()
