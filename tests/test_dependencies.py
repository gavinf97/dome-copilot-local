"""The checks in CI can import what the agent skill's scripts need."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skill" / "dome-agent-skill"


def test_the_dev_extra_has_requests_for_the_skill_tests():
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    dev = extras["optional-dependencies"]["dev"]
    assert any(re.match(r"requests\b", d) for d in dev)


def test_the_skill_job_in_ci_installs_the_skill_requirements():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = ci.split("\n  skill:\n", 1)[1].split("\n  secrets:\n", 1)[0]
    assert "skill/dome-agent-skill/scripts/requirements.txt" in job
    assert "'.[dev]'" in job
    assert "requests" in (SKILL / "scripts" / "requirements.txt").read_text()
