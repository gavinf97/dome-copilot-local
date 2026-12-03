import json

import pytest
import validate_entry
from conftest import REFERENCES, output, read_json, write_json
from dome_common import NULL_TEXT, PATHS


def test_the_example_is_valid_and_builds_the_committed_entry(answers_path, tmp_path, capsys):
    out = tmp_path / "dome-entry.json"
    assert validate_entry.main([str(answers_path), "--entry-out", str(out)]) == 0
    report = output(capsys)
    assert report["valid"] is True
    assert report["filled"] == 16 and report["not_reported"] == 5
    assert read_json(out) == read_json(REFERENCES / "entry_example_v1.json")


@pytest.mark.parametrize("name", ["entry_template_v1.json", "entry_example_v1.json"])
def test_reference_entries_fit_schema_v1(name):
    entry = read_json(REFERENCES / name)
    assert validate_entry.schema_problems(entry) == []


def test_the_built_entry_has_all_21_fields_and_is_marked_ai_generated(answers_path):
    entry = validate_entry.to_entry(read_json(answers_path))
    assert entry["isAiGenerated"] is True
    assert sorted(f"{s}/{f}" for s in ("dataset", "optimization", "model", "evaluation") for f in entry[s]) == sorted(PATHS)
    assert entry["optimization"]["meta"] == NULL_TEXT
    assert entry["publication"]["tags"] == entry["tags"]
    assert "quote" not in json.dumps(entry)


def change(path, edit):
    data = read_json(path)
    edit(data)
    write_json(path, data)


@pytest.mark.parametrize(
    "edit, where",
    [
        (lambda d: d["answers"].pop("model/output"), "model/output"),
        (lambda d: d["answers"]["model/output"].pop("quote"), "model/output"),
        (lambda d: d["answers"]["model/output"].update(confidence="certain"), "model/output"),
        (lambda d: d["answers"]["model/output"].update(source="memory"), "model/output"),
        (lambda d: d["answers"]["model/output"].update(source="none"), "model/output"),
        (lambda d: d["answers"]["model/output"].update(value=""), "model/output"),
        (lambda d: d["answers"]["model/output"].update(page=0), "model/output"),
        (lambda d: d["answers"]["model/output"].update(quote="x" * 2001), "model/output"),
        (lambda d: d["answers"].update({"model/score": {"value": "1"}}), "model/score"),
        (lambda d: d["publication"].update(year="23"), "publication/year"),
        (lambda d: d["publication"].update(title=""), "publication/title"),
        (lambda d: d["publication"].update(tags=["t"] * 51), "publication/tags"),
    ],
)
def test_problems_are_reported(answers_path, capsys, edit, where):
    change(answers_path, edit)
    assert validate_entry.main([str(answers_path)]) == 1
    report = output(capsys)
    assert report["valid"] is False
    assert where in [p["path"] for p in report["problems"]]


def test_an_empty_field_needs_no_quote_but_a_confidence(answers_path, capsys):
    change(answers_path, lambda d: d["answers"]["optimization/meta"].pop("confidence"))
    assert validate_entry.main([str(answers_path)]) == 1
    assert output(capsys)["problems"] == [{"path": "optimization/meta", "message": "Confidence must be high, medium or low."}]


def test_an_invalid_file_writes_no_entry(answers_path, tmp_path, capsys):
    change(answers_path, lambda d: d["answers"].pop("model/output"))
    out = tmp_path / "dome-entry.json"
    assert validate_entry.main([str(answers_path), "--entry-out", str(out)]) == 1
    capsys.readouterr()
    assert not out.exists()


def test_a_plain_entry_is_checked_against_the_schema(tmp_path, capsys):
    entry = read_json(REFERENCES / "entry_example_v1.json")
    path = tmp_path / "entry.json"
    write_json(path, entry)
    assert validate_entry.main([str(path)]) == 0
    assert output(capsys)["kind"] == "entry"

    entry["model"]["output"] = ""
    entry["tags"] = "not a list"
    write_json(path, entry)
    assert validate_entry.main([str(path)]) == 1
    paths = [p["path"] for p in output(capsys)["problems"]]
    assert "model/output" in paths and "tags" in paths
