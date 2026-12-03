import build_field_guide
import pytest
import yaml
from conftest import REFERENCES, output
from dome_common import NULL_TEXT, PATHS, SECTIONS, load_json, SCHEMA_PATH


def questionnaire(skip: str | None = None) -> str:
    data: dict = {"publication": {"tags": {"name": "Tags", "description": "Keywords.",
                                           "questions": [{"question": "Tags?", "guidance": "Mix terms.", "format": "List."}]}}}
    for section, fields in SECTIONS.items():
        data[section] = {}
        for field in fields:
            if f"{section}/{field}" == skip:
                continue
            data[section][field] = {
                "name": f"Name of {field}",
                "description": f"About {field}.",
                "questions": [{"question": f"What about {field}?", "guidance": "Look closely.",
                               "format": "Short.", "if_missing": NULL_TEXT}],
            }
    return yaml.safe_dump(data)


def test_the_guide_has_every_field_in_order():
    guide = build_field_guide.build(questionnaire(), load_json(SCHEMA_PATH), "dome-questionnaire.yml")
    positions = [guide.index(f"### `{path}`") for path in PATHS]
    assert positions == sorted(positions)
    assert "Schema v1.0.0: [D2]" in guide
    assert NULL_TEXT in guide
    assert "What about provenance?" in guide
    assert "\u2014" not in guide


def test_a_missing_field_stops_the_build():
    with pytest.raises(ValueError, match="evaluation/confidence"):
        build_field_guide.build(questionnaire(skip="evaluation/confidence"), load_json(SCHEMA_PATH), "q.yml")


def test_check_finds_a_stale_guide(tmp_path, capsys):
    source = tmp_path / "dome-questionnaire.yml"
    source.write_text(questionnaire(), encoding="utf-8")
    out = tmp_path / "guide.md"
    assert build_field_guide.main(["--questionnaire", str(source), "--out", str(out)]) == 0
    assert output(capsys)["ok"] is True
    assert build_field_guide.main(["--questionnaire", str(source), "--out", str(out), "--check"]) == 0
    capsys.readouterr()
    out.write_text(out.read_text() + "edited\n")
    assert build_field_guide.main(["--questionnaire", str(source), "--out", str(out), "--check"]) == 1
    assert "out of date" in output(capsys)["error"]


def test_the_committed_guide_is_current(capsys):
    source = build_field_guide.find_questionnaire()
    if source is None:
        pytest.skip("The vendored questionnaire is not beside the skill here.")
    code = build_field_guide.main(["--questionnaire", str(source), "--out", str(REFERENCES / "field_guide_v1.md"), "--check"])
    assert code == 0, output(capsys)
