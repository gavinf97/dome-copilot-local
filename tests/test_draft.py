import asyncio
import tempfile

import pytest

from dome_copilot.core import prompts_large
from dome_copilot.core.fields import PATHS
from dome_copilot.draft import BadRequest, draft, model, time_limits, version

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
    assert started["promptVersion"] == prompts_large.PROMPT_VERSION == version()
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
        {"pipeline": "4"},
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


TIME_NAMES = ("DOME_COPILOT_RUN_SECONDS", "DOME_COPILOT_CALL_SECONDS")


@pytest.fixture
def no_time_settings(monkeypatch):
    for name in TIME_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("no_time_settings")
@pytest.mark.parametrize(
    ("address", "limits"),
    [
        ("http://127.0.0.1:11434/v1", (3 * 3600, 1800)),
        ("http://localhost:8080", (3 * 3600, 1800)),
        ("http://192.168.1.20:8000/v1", (3 * 3600, 1800)),
        ("https://10.0.0.5/v1", (3 * 3600, 1800)),
        ("https://api.openai.com/v1", (1200, 300)),
        ("https://models.example.org/v1", (1200, 300)),
    ],
)
def test_a_local_model_gets_more_time(address, limits):
    assert time_limits(model(address, "m-1")) == limits


@pytest.mark.usefixtures("no_time_settings")
def test_the_time_limits_can_be_set(monkeypatch):
    local = "http://127.0.0.1:11434/v1"
    monkeypatch.setenv("DOME_COPILOT_RUN_SECONDS", "36000")
    monkeypatch.setenv("DOME_COPILOT_CALL_SECONDS", " 7200 ")
    assert time_limits(model(local, "m-1")) == (36000, 7200)
    assert time_limits(model("https://api.openai.com", "m-1")) == (36000, 7200)
    chosen = model(local, "m-1", run_seconds=600, call_seconds=60.5)
    assert time_limits(chosen) == (600, 60.5)
    assert time_limits(chosen, run_seconds=90, call_seconds=30) == (90, 30)
    assert time_limits(model(local, "m-1"), environ={}) == (3 * 3600, 1800)


@pytest.mark.parametrize("value", ["", "  "])
def test_an_empty_setting_is_left_out(monkeypatch, value):
    monkeypatch.setenv("DOME_COPILOT_RUN_SECONDS", value)
    monkeypatch.delenv("DOME_COPILOT_CALL_SECONDS", raising=False)
    assert time_limits(model("https://api.openai.com", "m-1")) == (1200, 300)


@pytest.mark.parametrize("value", ["soon", "0", "-5", "nan", "inf", "999999999"])
def test_a_bad_time_setting_is_refused(monkeypatch, value):
    monkeypatch.setenv("DOME_COPILOT_CALL_SECONDS", value)
    with pytest.raises(BadRequest) as caught:
        time_limits(model("https://api.openai.com", "m-1"))
    assert "DOME_COPILOT_CALL_SECONDS" in caught.value.message


@pytest.mark.parametrize("value", [0, -1, True, "60", float("nan"), 10**9])
def test_a_bad_time_limit_is_refused(fake, value):
    with pytest.raises(BadRequest):
        model(fake.url, "m-1", run_seconds=value)
    with pytest.raises(BadRequest):
        run(model(fake.url, "m-1"), call_seconds=value)
    assert fake.requests == []


@pytest.mark.usefixtures("no_time_settings")
def test_the_run_limit_stops_a_slow_run(fake):
    fake.delay = 2
    events = run(model(fake.url, "m-1"), run_seconds=0.5)
    assert events[-1]["type"] == "error"
    assert events[-1]["fatal"] is True
    assert events[-1]["message"] == "The run took too long and was stopped."


@pytest.mark.usefixtures("no_time_settings")
def test_the_call_limit_reaches_each_call(fake, monkeypatch):
    monkeypatch.setenv("DOME_COPILOT_CALL_SECONDS", "0.3")
    fake.delay = 1.5
    events = run(model(fake.url, "m-1"))
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "provider_down"
    assert events[-1]["message"] != "The run took too long and was stopped."


def test_a_looked_up_paper_that_is_not_the_pdf_is_warned_about(fake):
    known = {"title": "Counting real pebbles with a ruler", "doi": "10.5555/pebbles.1"}
    events = run(model(fake.url, "m-1"), known=known)
    codes = [w["code"] for w in of(events, "warning")]
    assert codes.count("publication_mismatch") == 2
    fits = {"title": "A random forest for sorting invented marbles"}
    events = run(model(fake.url, "m-1"), known=fits)
    assert "publication_mismatch" not in [w["code"] for w in of(events, "warning")]


def test_a_cut_prompt_stops_the_run_and_counts_the_call(fake):
    from .fake_provider import openai_reply

    def script(entry, _):
        return 200, {}, openai_reply(fake.text_for(entry), prompt=2051)

    fake.script = script
    events = run(model(f"{fake.url}/v1", "m-1"))
    errors = of(events, "error")
    assert len(errors) == 1
    assert (errors[0]["code"], errors[0]["fatal"]) == ("too_long", True)
    assert "read only 2,051 of about" in errors[0]["message"]
    assert "context window of the model is too small" in errors[0]["message"]
    assert of(events, "usage")[-1]["inputTokens"] == 2 * 2051
    assert not of(events, "done")


@pytest.mark.parametrize(
    "address", ["http://localhost:11434", "http://localhost:11434/v1", "http://127.0.0.1:11434/v1"]
)
def test_an_ollama_address_uses_the_native_api(address):
    chosen = model(address, "gemma3:4b")
    assert (chosen.provider.id, chosen.provider.adapter) == ("ollama", "ollama")
    assert chosen.provider.base_url == address.removesuffix("/v1")


def test_the_openai_address_of_ollama_is_used_only_when_asked_for():
    chosen = model("http://localhost:11434/v1", "gemma3:4b", provider="ollama-v1")
    assert (chosen.provider.adapter, chosen.provider.base_url) == (
        "openai",
        "http://localhost:11434/v1",
    )
    other = model("http://localhost:8080/v1", "m-1")
    assert (other.provider.id, other.provider.adapter) == ("custom", "openai")
