import asyncio
import tempfile

import pytest

from dome_copilot.core import prompts2
from dome_copilot.core.fields import PATHS
from dome_copilot.draft import BadRequest, draft, model, version

from .conftest import of
from .make_pdf import PAPER, paper

ANSWER_KEYS = {"type", "path", "value", "quote", "page", "document", "quoteVerified"}


def run(chosen, **over):
    events = []

    async def emit(event):
        events.append(event)

    over.setdefault("pdfs", [paper()])
    asyncio.run(draft(chosen, emit, **over))
    return events


def test_a_local_model_with_no_key_drafts_all_answers(fake):
    events = run(model(f"{fake.url}/v1/chat/completions", "qwen3:8b"))
    assert events[0]["type"] == "stage"
    assert events[-1] == {"type": "done", "answers": len(PATHS)}
    started = of(events, "started")[0]
    assert started["model"] == "qwen3:8b"
    assert started["promptVersion"] == prompts2.PROMPT_VERSION == version()
    answers = of(events, "answer")
    assert [a["path"] for a in answers] == list(PATHS)
    assert all(set(a) == ANSWER_KEYS for a in answers)
    assert all(u["costUsd"] is None for u in of(events, "usage"))
    assert {r["path"] for r in fake.requests} == {"/v1/chat/completions"}
    assert all("Authorization" not in r["headers"] for r in fake.requests)


def test_a_key_is_sent_to_the_model(fake):
    run(model(fake.url, "m-1", "sk-local-canary-123456"))
    assert {r["headers"]["Authorization"] for r in fake.requests} == {
        "Bearer sk-local-canary-123456"
    }


def test_open_text_takes_the_place_of_the_pdf(fake):
    text = "\n".join(line for page in PAPER for line in page)
    events = run(model(fake.url, "m-1"), pdfs=[], text=text, pipeline="1")
    assert of(events, "started")[0]["pages"] == 0
    assert of(events, "done")


def test_the_files_of_a_run_are_removed(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    run(model(fake.url, "m-1"), pdfs=[paper(), paper()])
    assert list(tmp_path.iterdir()) == []


def test_the_files_are_removed_when_the_run_is_stopped(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    fake.delay = 5

    async def go():
        async def emit(_):
            return None

        task = asyncio.create_task(draft(model(fake.url, "m-1"), emit, pdfs=[paper()]))
        await asyncio.sleep(1.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert list(tmp_path.iterdir()) == []


def test_a_spending_limit_holds_only_for_a_priced_model(fake):
    events = run(model(fake.url, "m-1"), max_cost_usd=0)
    assert of(events, "done")
    events = run(model(fake.url, "deepseek-flash"), max_cost_usd=0)
    assert of(events, "error")[-1]["code"] == "cost_cap"


@pytest.mark.parametrize(
    "over",
    [
        {"pipeline": "3"},
        {"task": "everything"},
        {"publication": "yes"},
        {"max_cost_usd": -1},
        {"max_cost_usd": float("nan")},
        {"max_cost_usd": True},
        {"title": "x" * 1001},
        {"pdfs": []},
        {"pdfs": [b"not a pdf at all"]},
        {"pdfs": [paper(), b"<html>"]},
        {"pdfs": [paper()], "text": "both"},
    ],
)
def test_a_bad_request_raises_before_any_call(fake, over):
    with pytest.raises(BadRequest) as caught:
        run(model(fake.url, "m-1"), **over)
    assert caught.value.message.endswith(".")
    assert fake.requests == []


@pytest.mark.parametrize(
    ("address", "name", "key"),
    [
        ("http://api.example.org/v1", "m-1", ""),
        ("https://api.example.org/v1", "a/../b", ""),
        ("https://api.example.org/v1", "m-1", "two words"),
    ],
)
def test_a_bad_model_raises_before_any_call(fake, address, name, key):
    with pytest.raises(BadRequest):
        run(model(address, name, key))
