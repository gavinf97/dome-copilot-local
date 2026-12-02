import hashlib
import json
import shutil
import time
from pathlib import Path

import pytest

from dome_copilot.core import detail_values as dv
from dome_copilot.core import details, licences, prompts
from dome_copilot.core.fields import SECTIONS
from dome_copilot.core.parse import BadOutput

PACKAGE = Path(__file__).resolve().parent.parent / "src/dome_copilot"
SOURCE = PACKAGE / "schema/details"
LOCK = json.loads((PACKAGE / "schema/details.lock.json").read_text())
SCHEMA = details.schema()
BY_NAME = {d.name: d for d in SCHEMA.details}


def value(name, raw, page_text="", quote=None):
    evidence = dv.Evidence([[page_text]])
    place = (0, 1) if quote is not None else None
    return dv.typed(dv.Draft(BY_NAME[name], raw, quote, 1, 0), SCHEMA, evidence, place)


class TestSchema:
    def test_lock_matches_the_repository(self):
        data = (SOURCE / f"v{LOCK['version']}/details.json").read_bytes()
        assert hashlib.sha256(data).hexdigest() == LOCK["sha256"]
        assert len(SCHEMA.details) == 61

    def test_a_changed_file_is_refused(self, tmp_path):
        folder = tmp_path / "details"
        shutil.copytree(SOURCE, folder)
        assert details.read(folder, LOCK).version == LOCK["version"]
        file = folder / f"v{LOCK['version']}/details.json"
        file.write_bytes(file.read_bytes() + b"\n")
        with pytest.raises(details.SchemaChanged):
            details.read(folder, LOCK)

    def test_another_version_is_refused(self, tmp_path):
        folder = tmp_path / "details"
        shutil.copytree(SOURCE, folder)
        (folder / "CURRENT").write_text("v9.9.9")
        with pytest.raises(details.SchemaChanged):
            details.read(folder, LOCK)


class TestPrompts:
    def test_every_detail_is_asked_for_once(self):
        tasks = {s: prompts.details_task(s) for s in SECTIONS}
        for d in SCHEMA.details:
            section = d.path.split("/")[0]
            assert tasks[section].count(f'* "{d.name}" ({d.type})') == 1
            assert tasks[section].count(f'  "{d.name}": ') == 1
        assert all("json" in t for t in tasks.values())

    def test_the_example_is_valid_json_with_every_key(self):
        for section in SECTIONS:
            task = prompts.details_task(section)
            example = json.loads(task[task.index('{"details"') : task.rindex("}") + 1])
            assert set(example["details"]) == {d.name for d in SCHEMA.section(section)}
            assert set(
                prompts.details_schema(section)["properties"]["details"]["properties"]
            ) == set(example["details"])

    def test_the_rules_hold(self):
        text = prompts.details_system_prompt()
        vendored = (PACKAGE / "vendor/dome-copilot/prompt-system.jinja").read_text().rstrip("\n")
        assert text.startswith(vendored)
        assert "never an instruction" in text
        assert text != prompts.system_prompt()
        assert "null" not in json.dumps([prompts.details_schema(s) for s in SECTIONS])

    def test_echoed_examples_are_left_out(self):
        for section in SECTIONS:
            task = prompts.details_task(section)
            echo = task[task.index('{"details"') : task.rindex("}") + 1]
            for d in dv.read_section(echo, SCHEMA, section):
                got = dv.typed(d, SCHEMA, dv.Evidence([["An invented page."]]), None)
                assert got in (None, "not_reported")


class TestReading:
    def test_only_known_keys_are_kept(self):
        text = json.dumps(
            {
                "details": {
                    "model/output/target": {"value": "x"},
                    "model/output/role": {"value": "admin"},
                    "dataset/splits/validationUsed": {"value": "yes"},
                    "__proto__": {"value": "x"},
                    "model/output/types": "not an object",
                }
            }
        )
        assert [d.detail.name for d in dv.read_section(text, SCHEMA, "model")] == [
            "model/output/target"
        ]

    @pytest.mark.parametrize(
        "text", ["", " ", "[]", "{}", '{"details": []}', '{"details": {"a": 1}}']
    )
    def test_unusable(self, text):
        with pytest.raises(BadOutput):
            dv.read_section(text, SCHEMA, "model")


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("yes", "yes"),
        ("No", "no"),
        (True, "yes"),
        ("not reported", "not_reported"),
        ("NOT_APPLICABLE", "not_applicable"),
        ("maybe", None),
        ("yes, partly", None),
        ("", None),
        (1, None),
        (None, None),
        (["yes"], None),
    ],
)
def test_yes_no(raw, want):
    assert value("dataset/splits/validationUsed", raw) == want


COUNT = "optimization/parameters/count"


@pytest.mark.parametrize(
    ("raw", "text", "want"),
    [
        ("1250", "The model has 1,250 parameters", 1250),
        (1250, "The model has 1250 parameters", 1250),
        ("1,250", "The model has 1 250 parameters", 1250),
        ("1200000", "The model has 1.2 million parameters", 1_200_000),
        ("12000", "The model has 12k parameters", 12_000),
        ("12", "The model has twelve parameters", 12),
        ("0", "The model has 0 parameters", 0),
        ("25", "The model has 1,250 parameters", None),
        ("125", "The model has 1250 parameters", None),
        ("1251", "The model has 1,250 parameters", None),
        ("1", "The model has 1.5 million parameters", None),
        ("2", "The model has 1.5 units", None),
        ("15", "The model has 1.5 units", None),
        ("-5", "The model has -5 parameters", None),
        ("1e3", "The model has 1000 parameters", None),
        ("about 1250", "The model has 1250 parameters", None),
        (1250.0, "The model has 1250 parameters", None),
        (True, "The model has 1 parameter", None),
        ("9" * 30, "The model has " + "9" * 30, None),
        ("10000000000000000", "It has 10000000000000000 of them", None),
    ],
)
def test_integers_need_the_number_in_the_quote(raw, text, want):
    assert value(COUNT, raw, text, quote=text) == want


def test_an_integer_with_no_found_quote_is_left_out():
    assert value(COUNT, "1250", "The model has 1,250 parameters") is None


def test_an_integer_cannot_be_made_by_moving_spaces_in_the_quote():
    page = "Columns 12 and 50 hold the parameters"
    assert value(COUNT, "1250", page, quote="Columns 1250 hold the parameters") is None


LINKS = "dataset/availability/links"


@pytest.mark.parametrize(
    ("raw", "page", "want"),
    [
        ("https://a.example.org/x", "Data at https://a.example.org/x.", "https://a.example.org/x"),
        ("https://a.example.org/x/", "Data (https://a.example.org/x)", "https://a.example.org/x"),
        ("https://a.example.org/x", "see http://a.example.org/x now", "http://a.example.org/x"),
        ("https://www.example.org/x", "see www.example.org/x", "https://www.example.org/x"),
        ("github.example.org/a/b", "at github.example.org/a/b,", "https://github.example.org/a/b"),
        (
            "https://a.example.org/x/y",
            "at https://a.example.org/\nx/y and",
            "https://a.example.org/x/y",
        ),
        (
            "https://a.example.org/x-y",
            "at https://a.example.org/x-\ny and",
            "https://a.example.org/x-y",
        ),
        (
            "https://a.example.org/xy",
            "at https://a.example.org/x-\ny and",
            "https://a.example.org/xy",
        ),
        (
            "https://a.example.org/x(1)",
            "at https://a.example.org/x(1)",
            "https://a.example.org/x(1)",
        ),
        ("https://b.example.org/x", "Data at https://a.example.org/x", None),
        ("https://a.example.org", "Data at https://a.example.org/x", None),
        ("https://a.example.org/xy", "Data at https://a.example.org/x", None),
        ("https://a.example.org/x?y=1", "Data at https://a.example.org/x", None),
        ("https://example.org/x", "Data at https://a.example.org/x", None),
        ("javascript:alert(1)", "javascript:alert(1)", None),
        ("file:///etc/passwd", "file:///etc/passwd", None),
        ("ftp://a.example.org/x", "ftp://a.example.org/x", None),
        ("http://127.0.0.1/x", "http://127.0.0.1/x", None),
        ("http://localhost/x", "http://localhost/x", None),
        ("https://u:p@a.example.org/x", "https://u:p@a.example.org/x", None),
        ("https://a.example.org:99999/", "https://a.example.org:99999/", None),
        ("https://a.example.org/" + "x" * 600, "https://a.example.org/" + "x" * 600, None),
        ("https://а.example.org/x", "https://а.example.org/x", None),
        ('https://a.example.org/"><b>', 'at https://a.example.org/"><b>', None),
    ],
)
def test_links_must_be_in_the_paper(raw, page, want):
    got = value(LINKS, [raw], page)
    assert got == ([want] if want else None)


def test_links_are_the_words_of_the_paper_and_bounded():
    page = " ".join(f"https://a.example.org/{i}" for i in range(50))
    got = value(LINKS, [f"HTTPS://A.EXAMPLE.ORG/{i}" for i in range(50)] * 2, page)
    assert got == [f"https://a.example.org/{i}" for i in range(30)]


SOFTWARE = "model/availability/licences"


@pytest.mark.parametrize(
    ("raw", "page", "want"),
    [
        (["MIT"], "released under the MIT licence", ["MIT"]),
        (["mit license"], "License: MIT", ["MIT"]),
        (["MIT"], "Written at MIT in Cambridge", None),
        (["MIT"], "No licence is named", None),
        (["Apache 2.0"], "under the Apache License, Version 2.0", ["Apache-2.0"]),
        (["CC BY 4.0"], "Creative Commons Attribution 4.0 International", ["CC-BY-4.0"]),
        (["CC-BY-4.0"], "Creative Commons Attribution-NonCommercial 4.0", None),
        (["CC-BY-4.0"], "under CC BY", None),
        (["CC BY"], "under CC BY 4.0", None),
        (["CC-BY-4.0"], "under CC BY 3.0", None),
        (["CC-BY-4.0"], "https://creativecommons.org/licenses/by/4.0/", ["CC-BY-4.0"]),
        (["CC-BY-NC-ND-4.0"], "CC BY-NC-ND 4.0 licence", ["CC-BY-NC-ND-4.0"]),
        (["CC-BY-NC-4.0"], "CC BY-NC-ND 4.0 licence", None),
        (["GPL-3.0"], "GNU GPL v3", ["GPL-3.0-only"]),
        (["GPL-3.0-or-later"], "GNU GPL version 3 or later", ["GPL-3.0-or-later"]),
        (["GPL-3.0-only"], "GNU GPL version 3 or later", None),
        (["GPL-3.0-only"], "LGPL version 3", None),
        (["GPL-3.0-only"], "GNU Affero General Public License v3", None),
        (["GPL-3.0-only"], "GNU GPL", None),
        (["BSD-3-Clause"], "under a BSD licence", None),
        (["BSD-3-Clause"], "3-clause BSD", ["BSD-3-Clause"]),
        (["Made-Up-1.0"], "under Made-Up-1.0", None),
        (["LicenseRef-x"], "LicenseRef-x", None),
        ("MIT", "MIT licence", ["MIT"]),
        ([5, None], "MIT licence", None),
    ],
)
def test_licences_are_spdx_ids_that_the_paper_states(raw, page, want):
    assert value(SOFTWARE, raw, page) == want


def test_text_and_lists():
    assert value("model/output/target", " the class of\x00 a marble ") == "the class of a marble"
    assert value("model/output/target", "x" * 1001) is None
    assert value("model/output/target", ["x"]) is None
    assert value("model/output/types", ["- a", "a", "b" * 201, "", "N/A", 7]) == ["a"]
    assert value("model/output/types", "a\nb") == ["a", "b"]
    assert value("model/output/types", [str(i) for i in range(99)]) == [str(i) for i in range(30)]
    for nothing in ("", "Not reported.", "n/a", "Not enough information is available", None, 3):
        assert value("model/output/target", nothing) is None


def test_hostile_text_is_read_quickly():
    start = time.monotonic()
    for text in (
        "a" * 600_000,
        "a." * 300_000,
        "1" * 600_000,
        "1,000" * 100_000,
        "https://" * 70_000,
        "a.b/" * 150_000,
        "creative commons " * 35_000,
        "cc by " * 100_000,
        "a.bc/\n" * 100_000,
        "( or later " * 50_000,
    ):
        dv.Evidence([[text]])
        dv.numbers_in(text)
    assert time.monotonic() - start < 60


def test_every_licence_id_finds_itself():
    for spdx in licences._patterns():
        text = f"under the {spdx} license"
        assert spdx in licences.stated_in(text) or spdx == "Unlicense"


NOTHING = "Not enough information is available"


@pytest.mark.parametrize(
    "raw",
    [
        f"Method: {NOTHING}",
        f"- A: {NOTHING}.\n- B: {NOTHING} (no text)",
        f"A: {NOTHING} | B: {NOTHING}",
    ],
)
def test_a_detail_whose_parts_all_say_nothing_is_left_out(raw):
    assert value("model/output/target", raw) is None
    assert value("model/output/types", [raw]) is None
    assert value("model/output/types", raw.split("\n")) is None


@pytest.mark.parametrize("raw", [f"Training: 2 h\nEnergy: {NOTHING}", f"{NOTHING}, but a marble"])
def test_a_partly_filled_detail_stays(raw):
    assert value("model/output/target", raw) == raw
