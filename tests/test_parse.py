import contextlib
import json
import time

import pytest

from dome_copilot.core import parse
from dome_copilot.core.fields import NULL_TEXT, SECTIONS


def answers(**fields):
    return json.dumps({"answers": {f"model/{k}": v for k, v in fields.items()}})


def test_fences_and_text_around_the_object_are_ignored():
    text = "Here it is:\n```json\n" + answers(output={"value": "Prediction Task: X"}) + "\n```"
    found = {a.path: a for a in parse.section(text, "model")}
    assert found["model/output"].value == "Prediction Task: X"


@pytest.mark.parametrize(
    "before",
    [
        '<think>Is it {"a": 1}? No.</think>\n',
        "<thinking>\nyes</thinking><think>and no</think> ",
        'So {"a": 2} is wrong.</think>\n',
    ],
)
def test_reasoning_before_the_object_is_ignored(before):
    inner = answers(output={"value": "Uses </think> and <think>x</think> tags"})
    for text in (before + inner, f"{before}```json\n{inner}\n```", inner):
        found = {a.path: a for a in parse.section(text, "model")}
        assert found["model/output"].value == "Uses </think> and <think>x</think> tags"


def test_reasoning_alone_is_not_an_answer():
    with pytest.raises(parse.BadOutput):
        parse.load_object("<think>I will write it")


def test_missing_fields_get_the_null_text_and_unknown_paths_go():
    text = json.dumps(
        {
            "answers": {
                "model/output": {"value": "X", "quote": "q", "page": "3"},
                "model/role": {"value": "admin"},
                "evaluation/method": {"value": "other section"},
                "__proto__": {"value": "x"},
            }
        }
    )
    found = parse.section(text, "model")
    assert [a.path for a in found] == [f"model/{f}" for f in SECTIONS["model"]]
    by = {a.path: a for a in found}
    assert by["model/duration"].value == NULL_TEXT
    assert by["model/duration"].quote is None
    assert by["model/output"].page == 3


@pytest.mark.parametrize(
    "value", ["", "  ", None, NULL_TEXT, NULL_TEXT + ".", NULL_TEXT.upper(), {}]
)
def test_an_empty_answer_is_the_null_text_with_no_quote(value):
    text = answers(output={"value": value, "quote": "invented", "page": 2})
    answer = next(a for a in parse.section(text, "model") if a.path == "model/output")
    assert (answer.value, answer.quote, answer.page) == (NULL_TEXT, None, None)


def test_no_is_an_answer():
    answer = parse.section(answers(output={"value": "No"}), "model")[1]
    assert answer.value == "No"


@pytest.mark.parametrize(
    "item",
    [
        {"value": "x", "quote": 5, "page": -1, "document": "z"},
        {"value": "x", "quote": ["q"], "page": True, "document": None},
        {"value": "x", "quote": "q" * 5000, "page": 10**12, "document": -3},
    ],
)
def test_odd_types_are_dropped(item):
    answer = parse.section(answers(output=item), "model")[1]
    assert (answer.quote, answer.page, answer.document) == (None, None, 0)


def test_long_and_dirty_values_are_bounded():
    answer = parse.section(answers(output={"value": "a\x00" * 20_000}), "model")[1]
    assert answer.value == "a" * parse.MAX_VALUE


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n ",
        "null",
        "[]",
        "sorry",
        "{",
        '{"answers": {}}',
        '{"answers": []}',
        '{"answers": {"other/x": {"value": "y"}}}',
        "{" * 5000 + "}" * 5000,
    ],
)
def test_unusable_output_raises(text):
    with pytest.raises(parse.BadOutput):
        parse.section(text, "model")


def test_gate():
    assert parse.gate('{"isMachineLearning": true, "reason": "a\\nb"}') == (True, "a b")
    assert parse.gate('{"isMachineLearning": "False"}') == (False, "")
    for text in ("", "True", '{"isMachineLearning": 1}', '{"isMachineLearning": "maybe"}'):
        with pytest.raises(parse.BadOutput):
            parse.gate(text)


NT = NULL_TEXT
FITTING = f"p > N: {NT}\nOver-fitting Evidence: {NT}"
FEATURES = f"Number of Features (f): {NT}\nTraining-Restricted Selection: {NT}"


@pytest.mark.parametrize(
    "value",
    [
        FITTING,
        FEATURES,
        f"p > N: {NT}.\nOver-fitting Evidence: {NT}.",
        f"- p > N: {NT}\n- Over-fitting Evidence: {NT}",
        f"* p > N: {NT}\n\n* Over-fitting Evidence: {NT}",
        f"\u2022 p > N: {NT}",
        f"1. p > N: {NT}\n2) Over-fitting Evidence: {NT}",
        f"**p > N:** {NT}\n**Over-fitting Evidence:** {NT}",
        f"p > N: {NT} (parameter count is not stated)\nOver-fitting Evidence: {NT} [no text].",
        f"Model A:\n- p > N: {NT}\nModel B:\n- p > N: {NT}",
        f"Execution Time: Training: {NT} | Inference: {NT}",
        f"Statistical Confidence: CIs: {NT}; p-values: {NT}",
        f"Dataset URL/License: {NT} | {NT}",
        f"p > N: {NT.upper()}\nOver-fitting Evidence: {NT.lower()}",
        f'p > N: "{NT}"',
        NT,
        f"{NT}.",
    ],
)
def test_parts_that_all_say_nothing_are_the_null_text(value):
    text = answers(output={"value": value, "quote": "a quote that should go", "page": 2})
    answer = next(a for a in parse.section(text, "model") if a.path == "model/output")
    assert (answer.value, answer.quote, answer.page) == (NT, None, None)


@pytest.mark.parametrize(
    "value",
    [
        f"p > N: No\nOver-fitting Evidence: {NT}",
        f"p > N: {NT}\nOver-fitting Evidence: Dropout",
        f"Number of Features (f): 12\nTraining-Restricted Selection: {NT}",
        f"p > N: {NT}, but early stopping was used",
        f"p > N: {NT} for the first model. The second has no.",
        f"p > N: {NT} (the test set has 91 items)",
        f"Code URL/License: https://example.org/x: {NT}",
        f"Code URL/License: https://example.org/x | {NT}",
        f"Early stopping was used. {NT}",
        f"{NT} and dropout",
        "p > N: No",
        "No",
        "Not enough information",
        "Enough information is available",
        f"p > N: {NT}\nDropout",
    ],
)
def test_a_partly_filled_answer_stays_as_it_is(value):
    text = answers(output={"value": value, "quote": "a quote that stays here", "page": 2})
    answer = next(a for a in parse.section(text, "model") if a.path == "model/output")
    assert (answer.value, answer.quote, answer.page) == (value, "a quote that stays here", 2)


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}' + " " * 190_000 + "x",
        "<think></think>" * 12_000 + '{"a": 1}',
        "```json\n" + "\n" * 190_000 + '{"a": 1}\n```',
    ],
)
def test_an_odd_answer_is_read_quickly(text):
    began = time.monotonic()
    with contextlib.suppress(parse.BadOutput):
        parse.load_object(text)
    assert time.monotonic() - began < 1


def test_a_very_long_answer_is_refused():
    with pytest.raises(parse.BadOutput):
        parse.load_object('{"a": "' + "x" * parse.MAX_ANSWER + '"}')
