"""The same cases for each adapter, against the local stand-in server. No network, no cost."""

import json

import pytest

from dome_copilot.core.errors import RunError
from dome_copilot.providers.caller import Call, Caller, LostCall, Provider
from dome_copilot.providers.ollama import OllamaCaller

from ..fake_provider import anthropic_reply, ollama_reply, openai_reply
from .conftest import DOWN, KEY, nap, ollama_provider, run

CALL = Call("system words", "paper words", "task words json", {"type": "object"}, 9000)
ADAPTERS = ("openai", "anthropic", "ollama")
CHAT_PATH = {"openai": "/chat/completions", "anthropic": "/messages", "ollama": "/api/chat"}


def good(adapter: str, text: str) -> bytes:
    return {"openai": openai_reply, "anthropic": anthropic_reply, "ollama": ollama_reply}[adapter](
        text
    )


def cut(adapter: str, text: str) -> bytes:
    if adapter == "openai":
        return openai_reply(text, "length")
    if adapter == "anthropic":
        return anthropic_reply(text, "max_tokens")
    return ollama_reply(text, "length")


def refused(adapter: str) -> bytes:
    if adapter == "openai":
        return openai_reply("", "content_filter")
    if adapter == "anthropic":
        return anthropic_reply("", "refusal")
    # Ollama has no refusal signal, so a refusal comes back as text that is not JSON.
    return ollama_reply("I cannot help with that.")


def ask(adapter: str, url: str):
    async def make(http):
        if adapter == "ollama":
            caller = OllamaCaller(http, ollama_provider(url), "", "m-1", sleep=nap)
        else:
            provider = Provider(adapter, adapter, adapter, url)
            caller = Caller(http, provider, KEY, "m-1", sleep=nap)
        return await caller.ask(CALL)

    return run(make)


def chats(fake, adapter):
    return [r for r in fake.requests if r["path"] == CHAT_PATH[adapter]]


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_a_good_reply(fake, adapter):
    fake.script = lambda e, _: (
        (200, {}, good(adapter, '{"a": 1}')) if e["path"] != "/api/show" else None
    )
    result = ask(adapter, fake.url)
    assert json.loads(result.text) == {"a": 1}
    assert not result.cut_short
    assert not result.declined
    assert result.output == 200
    assert len(chats(fake, adapter)) == 1
    assert KEY not in json.dumps(chats(fake, adapter)[0]["body"])


@pytest.mark.parametrize("adapter", ADAPTERS)
@pytest.mark.parametrize("body", [b"", b"not json", b"{"])
def test_bad_json_is_lost_and_not_asked_again(fake, adapter, body):
    fake.script = lambda e, _: (200, {}, body) if e["path"] != "/api/show" else None
    with pytest.raises(LostCall) as caught:
        ask(adapter, fake.url)
    assert caught.value.error.code == "provider_down"
    assert len(chats(fake, adapter)) == 1


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_a_refusal(fake, adapter):
    fake.script = lambda e, _: (200, {}, refused(adapter)) if e["path"] != "/api/show" else None
    result = ask(adapter, fake.url)
    if adapter == "ollama":
        assert not result.declined
        assert result.text == "I cannot help with that."
    else:
        assert result.declined


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_busy_then_an_answer(fake, adapter):
    def script(entry, _):
        if entry["path"] == "/api/show":
            return None
        if len(chats(fake, adapter)) == 1:
            return 429, {"retry-after": "1"}, b'{"error": "rate limit"}'
        return 200, {}, good(adapter, "{}")

    fake.script = script
    assert ask(adapter, fake.url).text == "{}"
    assert len(chats(fake, adapter)) == 2


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_a_reply_cut_short(fake, adapter):
    fake.script = lambda e, _: (
        (200, {}, cut(adapter, '{"a": ')) if e["path"] != "/api/show" else None
    )
    assert ask(adapter, fake.url).cut_short


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_a_server_that_is_down(adapter):
    with pytest.raises(RunError) as caught:
        ask(adapter, DOWN)
    assert caught.value.code == "provider_down"
    if adapter == "ollama":
        assert caught.value.message.startswith("Ollama is not answering at http://127.0.0.1:9")


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_busy_every_time_gives_up(fake, adapter):
    fake.script = lambda e, _: (429, {}, b"CANARY") if e["path"] != "/api/show" else None
    with pytest.raises(RunError) as caught:
        ask(adapter, fake.url)
    assert caught.value.code == "quota"
    assert "CANARY" not in caught.value.message
    assert len(chats(fake, adapter)) == 3
