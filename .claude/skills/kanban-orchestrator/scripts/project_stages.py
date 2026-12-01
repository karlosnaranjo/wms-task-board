#!/usr/bin/env python3
"""Etapas usadas, nombres visibles y ramas del proyecto según su perfil (solo stdlib, sin red).

Sin perfil o sin la clave correspondiente se devuelven los valores de siempre.
Uso: project_stages.py integration-branch|main-branch|stages
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import project_profile  # noqa: E402
from project_profile import STAGE_KEYS  # noqa: E402

DEFAULT_INTEGRATION = "develop"
DEFAULT_MAIN = "main"


def _section(profile, name):
    v = profile.get(name) if isinstance(profile, dict) else None
    return v if isinstance(v, dict) else {}


def used_stages(profile):
    used = _section(profile, "stages").get("used")
    if isinstance(used, list) and used:
        return [k for k in used if isinstance(k, str)]
    return list(STAGE_KEYS)


def stage_name(profile, key):
    name = _section(profile, "stages").get("names")
    if isinstance(name, dict) and isinstance(name.get(key), str) and name[key]:
        return name[key]
    return key


def _branch(profile, key, default):
    v = _section(profile, "branches").get(key)
    return v if isinstance(v, str) and v else default


def integration_branch(profile):
    return _branch(profile, "integration", DEFAULT_INTEGRATION)


def main_branch(profile):
    return _branch(profile, "main", DEFAULT_MAIN)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in ("integration-branch", "main-branch", "stages"):
        print("uso: project_stages.py integration-branch|main-branch|stages", file=sys.stderr)
        return 2
    try:
        profile = project_profile.load_profile()
    except project_profile.ProfileError as e:
        print(str(e), file=sys.stderr)
        return 2
    if argv[0] == "integration-branch":
        print(integration_branch(profile))
    elif argv[0] == "main-branch":
        print(main_branch(profile))
    else:
        for k in used_stages(profile):
            print(f"{k}\t{stage_name(profile, k)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
