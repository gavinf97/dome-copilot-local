import pytest

from dome_copilot.core import mode_short_context
from dome_copilot.providers import probe as probe_module
from dome_copilot.providers.caller import Provider
from dome_copilot.providers.catalog import load
from dome_copilot.providers.probe import ProbeResult, fits, probe, tuned

from ..fake_provider import anthropic_reply, ollama_reply, openai_reply
from .conftest import DOWN, KEY, ollama_provider, run

NAMED = Provider("openai", "OpenAI", "openai", "", tokens_field="max_completion_tokens")
GENERIC = Provider("custom", "your model", "openai", "", generic=True)


def check(provider, url, key=KEY, **options):
    from dataclasses import replace

    provider = replace(provider, base_url=url)
    return run(lambda http: probe(http, provider, key, "m-1", **options))


def mode(body):
    return body.get("response_format", {}).get("type", "none")


def test_a_named_service_that_works(fake):
    fake.script = lambda *_: (200, {}, openai_reply('{"ok": true}'))
    fake.models = [{"id": "m-1", "context_window": 128_000}]
    result = check(NAMED, fake.url)
    assert result == ProbeResult(True, True, "json_schema", 128_000, result.message)
    assert result.ok
    assert result.message.startswith("Connected.")
    body = fake.requests[0]["body"]
    assert body["max_completion_tokens"] == 512
    assert mode(body) == "json_schema"


def test_a_service_that_refuses_the_schema_steps_down(fake):
    def script(entry, _):
        if mode(entry["body"]) == "json_schema":
            return 400, {}, b"response_format json_schema is not supported"
        return 200, {}, openai_reply('{"ok": true}')

    fake.script = script
    result = check(GENERIC, fake.url)
    assert result.json_mode == "json_object"
    assert [mode(r["body"]) for r in fake.requests] == ["json_schema", "json_object"]


def test_a_service_that_refuses_both_ends_with_none(fake):
    def script(entry, _):
        if mode(entry["body"]) != "none":
            return 422, {}, b"unknown field response_format"
        return 200, {}, openai_reply('```json\n{"ok": true}\n```')

    fake.script = script
    result = check(GENERIC, fake.url)
    assert result.json_mode == "none"
    assert result.ok
    assert "drafts may fail" in result.message
    assert [mode(r["body"]) for r in fake.requests] == ["json_schema", "json_object", "none"]


def test_a_service_that_ignores_the_setting_is_asked_the_next_way(fake):
    fake.script = lambda *_: (200, {}, openai_reply("Sure, here it is."))
    result = check(GENERIC, fake.url)
    assert result.json_mode == "none"
    assert len(fake.requests) == 3


def test_a_named_service_with_plain_json_starts_there(fake):
    provider = Provider("deepseek", "DeepSeek", "openai", "", json_mode="json_object")
    fake.script = lambda *_: (200, {}, openai_reply('{"ok": true}'))
    assert check(provider, fake.url, list_kind="none").json_mode == "json_object"
    assert mode(fake.requests[0]["body"]) == "json_object"


def test_a_refused_key(fake):
    fake.script = lambda *_: (401, {}, b"CANARY")
    result = check(NAMED, fake.url)
    assert (result.reachable, result.key_accepted, result.json_mode) == (True, False, None)
    assert not result.ok
    assert "CANARY" not in result.message
    assert len(fake.requests) == 1


def test_no_credit(fake):
    fake.script = lambda *_: (429, {}, b"")
    result = check(NAMED, fake.url)
    assert (result.key_accepted, result.json_mode) == (True, None)


def test_a_service_that_is_down():
    result = check(NAMED, DOWN, local=True)
    assert not result.reachable
    assert DOWN in result.message


def test_a_model_the_service_does_not_offer(fake):
    fake.script = lambda *_: (404, {}, b"")
    result = check(NAMED, fake.url)
    assert result.reachable
    assert result.json_mode is None
    assert len(fake.requests) == 1


def test_anthropic_asks_once(fake):
    fake.script = lambda *_: (200, {}, anthropic_reply('{"ok": true}'))
    fake.models = [{"id": "m-1", "max_input_tokens": 1_000_000}]
    provider = Provider("anthropic", "Anthropic", "anthropic", "")
    result = check(provider, fake.url)
    assert (result.json_mode, result.context_tokens) == ("json_schema", 1_000_000)
    assert fake.requests[0]["path"] == "/messages"
    assert fake.gets[0]["headers"]["x-api-key"] == KEY


def test_a_cut_answer_still_shows_the_setting_works(fake):
    fake.script = lambda *_: (200, {}, openai_reply('{"ok": ', "length"))
    assert check(NAMED, fake.url).json_mode == "json_schema"


def test_ollama_with_its_context(fake):
    fake.context_length = 32_768
    fake.script = lambda e, _: (
        (200, {}, ollama_reply('{"ok": true}')) if e["path"] == "/api/chat" else None
    )
    result = check(ollama_provider(""), fake.url, key="", local=True)
    assert result == ProbeResult(True, None, "json_schema", 32_768, result.message)
    chat = next(r for r in fake.requests if r["path"] == "/api/chat")
    assert chat["body"]["format"]["required"] == ["ok"]


def test_ollama_without_the_model(fake):
    fake.script = lambda e, _: (
        (404, {}, b'{"error": "model not found"}') if e["path"] == "/api/chat" else None
    )
    result = check(ollama_provider(""), fake.url, key="", local=True)
    assert "ollama pull" in result.message


def test_ollama_not_running():
    result = check(ollama_provider(""), DOWN, key="", local=True)
    assert not result.reachable
    assert "ollama serve" in result.message


def test_tuned_profiles():
    worked = ProbeResult(True, True, "json_object", None, "")
    assert tuned(NAMED, worked).json_mode == "json_object"
    assert tuned(GENERIC, worked) == GENERIC
    assert tuned(NAMED, ProbeResult(True, True, "none", None, "")).generic


# A typical paper is about 60,000 characters, and a long one with supplements 300,000.
@pytest.mark.parametrize(
    ("chars", "context", "choice"),
    [
        (60_000, 128_000, "mode_large"),
        (60_000, 37_000, "mode_large"),
        (60_000, 30_000, "pipeline1_sections"),
        (60_000, 16_000, "pipeline3_passages"),
        (60_000, 11_008, "pipeline3_passages"),  # AI4EOSC's Mistral model, December 2026
        (60_000, 8_192, "too_small"),
        (60_000, 4_096, "too_small"),
        (300_000, 128_000, "mode_large"),
        (300_000, 110_000, "pipeline1_sections"),
        (300_000, 32_000, "pipeline3_passages"),
        (60_000, None, "unknown"),
    ],
)
def test_fits(chars, context, choice):
    found = fits(chars, context)
    assert found.choice == choice
    assert found.needed_sections < found.needed_pipeline2
    assert "—" not in found.message


def test_fits_says_the_numbers_when_too_small():
    found = fits(60_000, 8_192)
    assert "8,192" in found.message
    assert f"{found.needed_sections:,}" in found.message


def test_fits_edges():
    whole = fits(60_000, None).needed_pipeline2
    assert fits(60_000, whole).choice == "mode_large"
    assert fits(60_000, whole - 1).choice == "pipeline1_sections"
    sections = fits(60_000, None).needed_sections
    assert fits(60_000, sections - 1).choice == "pipeline3_passages"
    assert fits(60_000, 9_982).choice == "too_small"
    assert fits(60_000, 9_983).choice == "pipeline3_passages"
    assert fits(-5, None).needed_sections > 0


def test_the_room_of_pipeline_3_follows_its_calls():
    assert probe_module.PASSAGES_PROMPT_CHARS == mode_short_context.INPUT_CHARS
    assert probe_module.PASSAGES_OUTPUT == mode_short_context.LEAST_FIELD


def test_the_test_of_ai4eosc_is_not_streamed_and_its_profile_is_kept(fake):
    fake.script = lambda *_: (200, {}, openai_reply('{"ok": true}'))
    ai4eosc = load().get("ai4eosc").provider()
    result = check(ai4eosc, fake.url)
    assert (result.ok, result.json_mode) == (True, "none")
    body = fake.requests[0]["body"]
    assert body["stream"] is False
    assert "response_format" not in body
    assert tuned(ai4eosc, result) == ai4eosc
