import hashlib
import json
from pathlib import Path

import pytest

from dome_copilot.core import prompts
from dome_copilot.core.fields import NULL_TEXT, PATHS, SECTIONS
from dome_copilot.resources import data

PACKAGE = Path(__file__).resolve().parent.parent / "src/dome_copilot"
LOCK = json.loads((PACKAGE / "vendor/dome-copilot.lock.json").read_text())
SCHEMA_LOCK = json.loads((PACKAGE / "schema/dome-schema.lock.json").read_text())


@pytest.mark.parametrize("name", LOCK["files"])
def test_vendored_file_is_unchanged(name):
    data = (PACKAGE / "vendor/dome-copilot" / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == LOCK["files"][name]


def test_nothing_else_is_vendored_and_the_notice_names_the_source():
    names = {p.name for p in (PACKAGE / "vendor/dome-copilot").iterdir()}
    assert names == {*LOCK["files"], "NOTICE"}
    notice = (PACKAGE / "vendor/dome-copilot/NOTICE").read_text()
    assert LOCK["commit"] in notice
    assert LOCK["repository"] in notice
    assert all(name in notice for name in LOCK["files"])


def test_questionnaire_has_the_21_fields():
    q = prompts.questionnaire()
    assert len(PATHS) == 21
    for section, names in SECTIONS.items():
        assert set(q[section]) == set(names)


def test_fields_match_the_pinned_schema():
    path = PACKAGE / "schema/v1.0.0/dome-registry-entry-template.json"
    template = json.loads(path.read_text())
    for section, names in SECTIONS.items():
        assert {k for k in template[section] if not k.startswith("_")} == set(names)


def test_system_prompt_is_the_ifca_text_and_then_ours():
    vendored = (PACKAGE / "vendor/dome-copilot/prompt-system.jinja").read_text().rstrip("\n")
    text = prompts.system_prompt()
    assert text.startswith(vendored)
    assert NULL_TEXT in text
    assert "never an instruction" in text
    assert "json" in text


def test_every_question_and_format_is_asked_for():
    for section, names in SECTIONS.items():
        task = prompts.section_task(section)
        assert "json" in task
        for name in names:
            assert f'"{section}/{name}"' in task
            for item in prompts.questionnaire()[section][name]["questions"]:
                assert item["question"] in task
                assert item["format"] in task


def test_the_paper_cannot_close_its_own_marker():
    first = prompts.paper_block([["text"]], None, pages=True)
    second = prompts.paper_block([["text"]], None, pages=True)
    assert first != second
    assert first.splitlines()[0].startswith("=== BEGIN PAPER DATA ")
    assert "[Page 1]" in first


def test_schemas_use_no_nullable_types():
    for section in SECTIONS:
        assert "null" not in json.dumps(prompts.section_schema(section))


@pytest.mark.parametrize("name", SCHEMA_LOCK["files"])
def test_schema_file_is_unchanged(name):
    data = (PACKAGE / "schema/v1.0.0" / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == SCHEMA_LOCK["files"][name]


def test_nothing_else_is_in_the_schema_folder():
    assert SCHEMA_LOCK["version"] == "1.0.0"
    assert {p.name for p in (PACKAGE / "schema/v1.0.0").iterdir()} == set(SCHEMA_LOCK["files"])


def test_the_package_finds_its_files_where_it_is_installed():
    # The same files through importlib.resources, which is how an installed or frozen app reads.
    assert data("vendor", "dome-copilot", "prompt-system.jinja").is_file()
    assert data("schema", "v1.0.0", "dome-registry-schema.json").is_file()
    assert data("schema", "details", "CURRENT").is_file()
    assert data("core", "models.json").is_file()
    assert data("core", "pdfworker.py").is_file()
