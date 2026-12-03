import json
import shutil
import subprocess
import sys
from pathlib import Path

import check_entry_points
import pytest
from conftest import SCRIPTS, SKILL

REPO = SKILL.parent.parent
# Before the files are merged they sit in skill/root. After, they sit at the repository root.
ENTRY_ROOT = REPO / "skill" / "root" if (REPO / "skill" / "root" / "AGENTS.md").is_file() else REPO
FILES = ["AGENTS.md", "GEMINI.md", "gemini-extension.json", ".claude-plugin/marketplace.json",
         ".cursor/rules/dome-agent-skill.mdc"]


@pytest.fixture()
def entry_copy(tmp_path: Path) -> Path:
    for rel in FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ENTRY_ROOT / rel, tmp_path / rel)
    return tmp_path


def test_entry_points_agree_with_skill_md():
    result = check_entry_points.check(REPO, ENTRY_ROOT)
    assert result["ok"], result["problems"]


def test_each_entry_point_names_the_one_skill_md():
    for rel in ("AGENTS.md", "GEMINI.md", ".cursor/rules/dome-agent-skill.mdc"):
        assert "`skill/dome-agent-skill/SKILL.md`" in (ENTRY_ROOT / rel).read_text(encoding="utf-8")


def test_a_changed_block_is_found_and_fixed(entry_copy):
    agents = entry_copy / "AGENTS.md"
    agents.write_text("# Other instructions\n\n" + agents.read_text().replace("step by step", "loosely"))
    result = check_entry_points.check(REPO, entry_copy)
    assert any(p.startswith("AGENTS.md") for p in result["problems"])
    fixed = check_entry_points.check(REPO, entry_copy, fix=True)
    assert fixed["fixed"] == ["AGENTS.md"]
    assert check_entry_points.check(REPO, entry_copy)["ok"]
    assert agents.read_text().startswith("# Other instructions\n\n")


def test_a_changed_cursor_description_is_found(entry_copy):
    rule = entry_copy / ".cursor/rules/dome-agent-skill.mdc"
    rule.write_text(rule.read_text().replace("Use this skill whenever", "Use this rule whenever", 1))
    result = check_entry_points.check(REPO, entry_copy)
    assert any("description differs" in p for p in result["problems"])


def test_a_version_out_of_step_is_found(entry_copy):
    path = entry_copy / "gemini-extension.json"
    data = json.loads(path.read_text())
    data["version"] = "9.9.9"
    path.write_text(json.dumps(data))
    result = check_entry_points.check(REPO, entry_copy)
    assert "gemini-extension.json: version differs from SKILL.md metadata.version." in result["problems"]


def test_every_script_has_help_and_runs_on_python3():
    for script in sorted(SCRIPTS.glob("*.py")):
        if script.name.startswith("dome_"):
            continue
        done = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, (script.name, done.stderr)
        assert "usage:" in done.stdout
