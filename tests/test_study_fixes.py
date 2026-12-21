"""The fixes from the Copilot study of December 2026, the same as in DOME Registry v3.

Answers are Markdown lists sent as a list of lines, the stricter machine learning check is for
large models only, and passages fill the room best first.
"""

import json

from dome_copilot.core import (
    mode_large,
    mode_short_context,
    parse,
    prompts,
    prompts_large,
    prompts_short_context,
    run,
)
from dome_copilot.core.fields import NULL_TEXT, PATHS
from dome_copilot.core.retrieve import Index

from .conftest import of
from .fake_provider import openai_reply, section_of
from .test_retrieve import paper

LINES = ["- **Split Counts**:", "  - **Training set**: 3000", "  - **Test set**: 1321"]
STRICT = "The answer is false for a review"


def test_a_list_of_lines_is_one_markdown_value():
    item = {"value": LINES, "quote": "into 3000 training", "page": 1, "document": 0}
    answer = parse.answer("dataset/splits", item)
    assert answer.value == "\n".join(LINES)


def test_a_list_that_says_nothing_is_the_null_text():
    item = {"value": [NULL_TEXT], "quote": "", "page": 0, "document": 0}
    assert parse.answer("dataset/splits", item).value == NULL_TEXT


def test_every_mode_asks_for_markdown_lists():
    system = prompts.system_prompt()
    assert '"- **Label**: content"' in system
    assert "Do not copy the Format text" in system
    assert "No other Markdown" not in system
    # Null text goes on the empty items alone, and nested labels are names, never "Entry".
    assert "When only some items" in system
    assert "Entry" not in prompts.SAMPLE
    for schema in (
        prompts.section_schema("dataset"),
        prompts_large.draft_all_schema(),
        prompts_short_context.field_schema("dataset/splits"),
    ):
        assert json.dumps(prompts.LINES) in json.dumps(schema)
    assert prompts.SAMPLE in prompts_large.draft_all_task()
    assert prompts.SAMPLE in prompts_short_context.field_task("dataset/splits", "")


def test_the_strict_check_is_for_large_models_only():
    assert STRICT in prompts.gate_task(True)
    assert STRICT not in prompts.gate_task()
    assert STRICT in prompts_large.gate_task(True)
    assert run.Run.STRICT_GATE is False
    assert mode_large.Run2.STRICT_GATE is True
    assert mode_short_context.Run3.STRICT_GATE is False
    assert STRICT not in prompts_short_context.card_task(False)


def test_passages_fill_the_room_best_first():
    index = Index([paper()], numbered=True)
    query = "zircon benchmark held out marbles"
    small = index.search_fill(query, None, 9_000)
    large = index.search_fill(query, None, 20_000)
    assert len(index.render(small)) <= 9_000
    assert len(index.render(large)) <= 20_000
    assert "zircon" in index.render(small)
    assert len(large) >= len(small)
    assert len(index.search_fill(query, None, 200_000, most=3)) <= 3
    # When no passage fits, the best one is still read, cut to the room.
    assert index.search_fill(query, None, 100)


def test_every_field_has_its_words():
    assert set(prompts_short_context.FIELD_WORDS) == set(PATHS)


TOO_LONG = b'{"error": {"message": "This model\'s maximum context length is 8192 tokens."}}'


def answer_of(events, path):
    return next((e["value"] for e in of(events, "answer") if e["path"] == path), None)


def test_a_retry_that_no_longer_fits_costs_one_section_in_the_small_model_mode(service, fake):
    # The line that asks again took a paper that only just fitted past the limit of the model.
    def script(entry, _):
        task = fake.task(entry)
        if section_of(task) != "model":
            return None
        if prompts.RETRY_LINE.strip() in task:
            return 400, {}, TOO_LONG
        return 200, {}, openai_reply("not json")

    fake.script = script
    events = service.run()
    errors = of(events, "error")
    assert [(e["fatal"], "Model section" in e["message"]) for e in errors] == [(False, True)]
    assert events[-1]["type"] == "done"
    assert answer_of(events, "dataset/splits")


def test_a_paper_too_long_at_the_first_ask_still_ends_the_run(service, fake):
    def script(entry, _):
        if section_of(fake.task(entry)) == "model":
            return 400, {}, TOO_LONG
        return None

    fake.script = script
    events = service.run()
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "too_long"
    assert events[-1]["fatal"] is True
