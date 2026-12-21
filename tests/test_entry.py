import copy
import json

import pytest

from dome_copilot.core import prompts_large
from dome_copilot.core.fields import NULL_TEXT, PATHS, SECTIONS
from dome_copilot.entry import PUBLICATION_FIELDS, Invalid, build, validate

from .conftest import of
from .make_pdf import PAPER, make_pdf
from .test_publication import FRONT, GOOD, TITLE, playing

MODEL = "qwen3:8b"
VERSION = prompts_large.PROMPT_VERSION


def answer(path, value, quote=None, page=None, verified=False):
    return {
        "type": "answer",
        "path": path,
        "value": value,
        "quote": quote,
        "page": page,
        "document": 0,
        "quoteVerified": verified,
    }


def events(*more, done=True):
    out = [{"type": "started", "model": MODEL, "promptVersion": VERSION, "pages": 2}]
    out += [answer(p, NULL_TEXT) for p in PATHS if p not in {m.get("path") for m in more}]
    out += list(more)
    return out + ([{"type": "done", "answers": 21}] if done else [])


def test_a_whole_run_becomes_a_valid_document(service2, fake):
    front = FRONT.replace("ran-\ndom", "random").split("\n") + ["More words here."] * 12
    playing(fake, GOOD)
    run = service2.run([make_pdf([front, PAPER[1]])], publication=True)
    assert of(run, "publication")

    draft = build(run, publication={"journal": "Journal of Invented Marbles"}, host="localhost")
    entry = draft.entry
    validate(entry)
    assert json.loads(json.dumps(entry)) == entry
    assert entry["x-dome-schema-version"] == "1.0.0"
    assert entry["isAiGenerated"] is True
    assert entry["public"] is False
    assert entry["publication"]["title"] == TITLE
    assert entry["publication"]["doi"] == "10.5555/marble.2024.7"
    assert entry["publication"]["journal"] == "Journal of Invented Marbles"
    for section, names in SECTIONS.items():
        assert set(entry[section]) == set(names)
    assert entry["dataset"]["splits"] == "Split Counts: Train: 3000, Test: 1321"
    assert entry["model"]["output"] == NULL_TEXT

    evidence = draft.evidence
    assert evidence["finished"] is True
    assert evidence["promptVersion"] == VERSION
    found = evidence["fields"]["dataset/splits"]
    assert found["quote"].startswith("into 3000 training and 1321 test marbles")
    assert (found["quoteVerified"], found["page"], found["document"]) == (True, 2, 0)
    assert (found["model"], found["host"], found["promptVersion"]) == (
        "deepseek-flash",
        "localhost",
        VERSION,
    )
    # This quote is not in the paper, so it is marked as not found.
    assert evidence["fields"]["dataset/provenance"]["quoteVerified"] is False
    assert evidence["publication"]["title"] == {"value": TITLE, "page": 1}
    assert "journal" not in evidence["publication"]


def test_a_field_the_paper_says_nothing_about_keeps_the_null_text():
    draft = build(events())
    for section, names in SECTIONS.items():
        assert all(draft.entry[section][n] == NULL_TEXT for n in names)
    for path in PATHS:
        assert draft.evidence["fields"][path] == {
            "quote": None,
            "page": None,
            "document": 0,
            "quoteVerified": False,
            "model": MODEL,
            "host": None,
            "promptVersion": VERSION,
        }


def test_a_null_text_never_carries_a_quote():
    odd = answer("dataset/splits", NULL_TEXT, "a quote the model gave anyway", 3, True)
    found = build(events(odd)).evidence["fields"]["dataset/splits"]
    assert (found["quote"], found["page"], found["quoteVerified"]) == (None, None, False)


def test_a_field_with_no_answer_is_empty_and_has_no_evidence():
    run = [e for e in events(done=False) if e.get("path", "").split("/")[0] != "evaluation"]
    draft = build(run)
    assert all(v == "" for v in draft.entry["evaluation"].values())
    assert not any(p.startswith("evaluation/") for p in draft.evidence["fields"])
    assert draft.evidence["finished"] is False


def test_an_unverified_quote_is_marked():
    told = answer("model/output", "Output: a class", "words that are not in it", 4, False)
    found = build(events(told)).evidence["fields"]["model/output"]
    assert (found["quote"], found["page"], found["quoteVerified"]) == (
        "words that are not in it",
        4,
        False,
    )


def test_the_record_comes_before_what_the_paper_prints():
    printed = [
        {"type": "publication", "field": "title", "value": "Title from the paper", "page": 1},
        {"type": "publication", "field": "year", "value": "2025", "page": 1},
        {"type": "publication", "field": "journal", "value": "Not read from a paper", "page": 1},
    ]
    record = {"title": "Title from the record", "pmid": "12345678", "unknown": "dropped"}
    draft = build([*events(), *printed], publication=record)
    found = draft.entry["publication"]
    assert set(found) == {*PUBLICATION_FIELDS, "tags"}
    assert found["title"] == "Title from the record"
    assert found["year"] == "2025"
    assert found["pmid"] == "12345678"
    assert found["journal"] == ""
    assert set(draft.evidence["publication"]) == {"year"}


def test_tags_are_tidied_and_public_is_kept():
    draft = build(
        events(), tags=["  protein  structure", "protein structure", "", "x" * 300], public=True
    )
    assert draft.entry["tags"] == ["protein structure", "x" * 100]
    assert draft.entry["publication"]["tags"] == draft.entry["tags"]
    assert draft.entry["public"] is True


def test_details_and_other_events_are_left_out():
    more = [
        {"type": "detail", "path": "dataset/splits", "key": "trainTestPoints", "value": "3000"},
        {"type": "answer", "path": "dataset/extra", "value": "not a field"},
        {
            "type": "review",
            "kind": "wrong",
            "paths": ["dataset/splits"],
            "reason": "",
            "changed": False,
        },
    ]
    draft = build([*events(), *more])
    assert "extra" not in draft.entry["dataset"]
    assert set(draft.evidence["fields"]) == set(PATHS)


def test_validate_refuses_what_the_schema_refuses():
    entry = build(events()).entry
    validate(entry)

    wrong_type = copy.deepcopy(entry)
    wrong_type["dataset"]["splits"] = 5
    missing = copy.deepcopy(entry)
    del missing["optimization"]["meta"]
    no_section = copy.deepcopy(entry)
    del no_section["evaluation"]
    human = copy.deepcopy(entry)
    human["isAiGenerated"] = False
    bad_tags = copy.deepcopy(entry)
    bad_tags["tags"] = [1]

    for bad, where in [
        (wrong_type, "dataset/splits"),
        (missing, "optimization/meta"),
        (no_section, "evaluation"),
        (human, "isAiGenerated"),
        (bad_tags, "tags/0"),
    ]:
        with pytest.raises(Invalid) as caught:
            validate(bad)
        assert any(p.startswith(where) or where in p for p in caught.value.problems)
