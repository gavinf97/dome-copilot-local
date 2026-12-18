import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from dome_copilot.core.errors import RunError
from dome_copilot.providers import (
    CUSTOM,
    Call,
    Caller,
    LostCall,
    Refused,
    new_http_client,
    provider_for,
)
from dome_copilot.providers.caller import EMBED_BATCH, MAX_STEPS
from dome_copilot.providers.catalog import load

from .fake_provider import anthropic_reply, openai_reply, vector

CALL = Call("system words", "paper words", "task words json", {"type": "object"}, 9000)
KEY = "sk-" + "canary-" * 3


async def _nap(_: float) -> None:
    return None


def ask(provider, url, *, thinking=False, model="m-1", key=KEY):
    async def go():
        async with new_http_client() as http:
            caller = Caller(
                http, replace(provider, base_url=url), key, model, thinking=thinking, sleep=_nap
            )
            return await caller.ask(CALL)

    return asyncio.run(go())


KNOWN = load().known_by_host()
# The hosts that DOME Registry v3 had profiles for, which these lifted tests cover.
V3_HOSTS = (
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "api.mistral.ai",
    "api.deepseek.com",
    "vllm.cloud.ai4eosc.eu",
)
ALL = {KNOWN[host].id: KNOWN[host] for host in V3_HOSTS}


def test_addresses_are_https_constants():
    for host, provider in KNOWN.items():
        assert provider.base_url.startswith(f"https://{host}")


@pytest.mark.parametrize("name", [n for n in ALL if n not in ("anthropic", "ai4eosc")])
def test_openai_shape(fake, name):
    fake.script = lambda *_: (200, {}, openai_reply('{"a": 1}', prompt=1000, cached=900))
    result = ask(ALL[name], fake.url)
    assert (result.text, result.input_miss, result.input_hit) == ('{"a": 1}', 100, 900)
    request = fake.requests[0]
    body = request["body"]
    assert request["path"] == "/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert body["messages"][0] == {"role": "system", "content": "system words"}
    assert body["messages"][1]["content"].startswith("paper words")
    assert KEY not in json.dumps(body)
    limit = "max_completion_tokens" if name == "openai" else "max_tokens"
    assert body[limit] == 9000
    expected = "json_object" if name in ("deepseek", "mistral") else "json_schema"
    assert body["response_format"]["type"] == expected
    if name == "deepseek":
        assert body["thinking"] == {"type": "disabled"}
    else:
        assert "thinking" not in body
    assert ("temperature" in body) == (name in ("deepseek", "mistral"))


def test_thinking_can_be_turned_on(fake):
    ask(ALL["deepseek"], fake.url, thinking=True)
    body = fake.requests[0]["body"]
    assert body["thinking"] == {"type": "enabled"}
    assert "temperature" not in body


def test_anthropic_shape(fake):
    fake.script = lambda *_: (200, {}, anthropic_reply('{"a": 1}'))
    result = ask(ALL["anthropic"], fake.url)
    assert (result.text, result.input_miss, result.output) == ('{"a": 1}', 3000, 200)
    request = fake.requests[0]
    body = request["body"]
    assert request["path"] == "/messages"
    assert request["headers"]["x-api-key"] == KEY
    assert "anthropic-version" in {k.lower() for k in request["headers"]}
    assert body["system"] == "system words"
    assert body["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert not {"temperature", "thinking", "top_p"} & set(body)


def test_a_refusal_and_a_cut_answer_are_seen(fake):
    fake.script = lambda *_: (200, {}, anthropic_reply("", "refusal"))
    assert ask(ALL["anthropic"], fake.url).declined
    fake.script = lambda *_: (200, {}, openai_reply("{", "length"))
    assert ask(ALL["openai"], fake.url).cut_short


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, b"CANARY", "key_refused"),
        (403, b"CANARY", "key_refused"),
        (400, b'{"error": "API key not valid CANARY"}', "key_refused"),
        (402, b"CANARY", "quota"),
        (429, b"CANARY", "quota"),
        (413, b"CANARY", "too_long"),
        (400, b'{"error": {"code": "context_length_exceeded"}}', "too_long"),
        (400, b"CANARY", "internal"),
        (422, b"CANARY", "internal"),
        (404, b"CANARY", "internal"),
        (500, b"CANARY", "provider_down"),
        (503, b"CANARY", "provider_down"),
        (301, b"CANARY", "provider_down"),
        (307, b"CANARY", "provider_down"),
    ],
)
def test_statuses_map_to_codes_without_the_body(fake, status, body, code):
    fake.script = lambda *_: (status, {"location": "http://127.0.0.1:1/elsewhere"}, body)
    with pytest.raises(RunError) as caught:
        ask(ALL["openai"], fake.url)
    assert caught.value.code == code
    assert "CANARY" not in caught.value.message + str(caught.value) + repr(caught.value)
    assert KEY not in caught.value.message
    assert len(fake.requests) == (3 if status in (429, 500, 503) else 1)


def test_a_redirect_is_never_followed(fake):
    fake.script = lambda *_: (307, {"location": f"{fake.url}/stolen"}, b"")
    with pytest.raises(RunError):
        ask(ALL["openai"], fake.url)
    assert [r["path"] for r in fake.requests] == ["/chat/completions"]


def test_a_busy_provider_is_tried_again(fake):
    fake.script = lambda _, n: (503, {"retry-after": "1"}, b"") if n < 3 else None
    assert ask(ALL["openai"], fake.url).text
    assert len(fake.requests) == 3


@pytest.mark.parametrize("body", [b"", b"not json", b"x" * 3_000_000])
def test_a_bad_body_is_lost_and_not_paid_for_twice(fake, body):
    fake.script = lambda *_: (200, {}, body)
    with pytest.raises(LostCall) as caught:
        ask(ALL["openai"], fake.url)
    assert caught.value.error.code == "provider_down"
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "data", [[], {}, {"choices": []}, {"choices": [1]}, {"choices": [{"message": 3}], "usage": 1}]
)
def test_odd_shapes_give_blank_text(fake, data):
    fake.script = lambda *_: (200, {}, json.dumps(data).encode())
    result = ask(ALL["openai"], fake.url)
    assert (result.text, result.input_miss, result.output) == ("", 0, 0)


def test_no_connection():
    with pytest.raises(RunError) as caught:
        ask(ALL["openai"], "http://127.0.0.1:9")
    assert caught.value.code == "provider_down"


def test_a_slow_provider_is_lost(fake, monkeypatch):
    monkeypatch.setattr("dome_copilot.providers.caller.CALL_SECONDS", 0.3)
    fake.delay = 2
    with pytest.raises(LostCall):
        ask(ALL["openai"], fake.url)
    assert len(fake.requests) == 1


def test_an_unsafe_model_is_refused():
    with pytest.raises(RunError):
        ask(ALL["openai"], "http://127.0.0.1:9", model="a/../b")


def test_the_client_uses_the_proxy_and_no_redirects(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    client = new_http_client()
    assert client.follow_redirects is False
    assert client.trust_env is True

    async def go():
        async with client:
            await client.get("https://api.example.org/")

    with pytest.raises(httpx.ConnectError):
        asyncio.run(go())


def test_the_profile_follows_the_host():
    def base(text):
        found = provider_for(text, KNOWN)
        return (found.id, found.base_url)

    assert base("https://api.openai.com") == ("openai", "https://api.openai.com/v1")
    assert base("https://API.openai.com/evil/path") == ("openai", "https://api.openai.com/v1")
    assert base("https://api.anthropic.com/v1") == ("anthropic", "https://api.anthropic.com/v1")
    assert base("https://vllm.cloud.ai4eosc.eu/v1") == (
        "ai4eosc",
        "https://vllm.cloud.ai4eosc.eu/v1",
    )
    for other in ("https://api.openai.com.example.org/v1", "https://x.api.openai.com"):
        assert base(other) == ("custom", other)
    # A known host on another port or over http is not the company's own service.
    assert base("https://api.openai.com:8443/v1")[0] == "custom"
    assert base("http://localhost:11434/v1/chat/completions") == (
        "custom",
        "http://localhost:11434/v1",
    )
    for bad in ("nonsense", "http://api.openai.com/v1", "ftp://localhost"):
        with pytest.raises(Refused):
            provider_for(bad)


def through_generic(fake, calls=1, key=KEY):
    """The answer of a host without a profile, such as a model on this computer."""

    async def go():
        async with new_http_client() as http:
            custom = replace(CUSTOM, base_url=fake.url)
            caller = Caller(http, custom, key, "org/m-1", sleep=_nap)
            return [await caller.ask(CALL) for _ in range(calls)][-1]

    return asyncio.run(go())


def answered(status, data):
    return status, {}, data


def test_a_typed_address_gets_the_key_as_a_bearer_token(fake):
    fake.script = lambda *_: answered(200, openai_reply('{"a": 1}'))
    assert through_generic(fake).text == '{"a": 1}'
    request = fake.requests[0]
    assert request["path"] == "/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    body = request["body"]
    assert body["response_format"]["type"] == "json_schema"
    assert body["max_tokens"] == 9000
    assert not {"temperature", "thinking"} & set(body)
    assert KEY not in json.dumps(body)


def test_a_local_model_without_a_key_gets_no_authorization(fake):
    fake.script = lambda *_: answered(200, openai_reply("{}"))
    assert through_generic(fake, key="").text == "{}"
    assert "Authorization" not in fake.requests[0]["headers"]


@pytest.mark.parametrize("key", ["has space", "line\nbreak", "x" * 513, "\u00e9t\u00e9"])
def test_a_key_that_could_break_a_header_is_refused(key):
    with pytest.raises(RunError):
        ask(ALL["openai"], "http://127.0.0.1:9", key=key)


@pytest.mark.parametrize("url", ["http://api.example.org/v1", "http://8.8.8.8", "file:///etc"])
def test_a_caller_never_sends_to_an_address_that_is_not_allowed(url):
    with pytest.raises(Refused):
        ask(ALL["openai"], url)


@pytest.mark.parametrize(
    ("words", "refuses", "ends"),
    [
        # Each one refuses a request until it is asked in the way it can answer.
        (b"unknown response_format json_schema", lambda b: mode(b) == "json_schema", "json_object"),
        (b"response_format is not supported", lambda b: mode(b) != "none", "none"),
        (b"no", lambda b: mode(b) != "none" or "max_tokens" in b, "none"),
        (
            b"use max_completion_tokens instead of max_tokens",
            lambda b: "max_tokens" in b,
            "json_schema",
        ),
        (b"max_tokens is too large", lambda b: sized(b) > 5000, "json_schema"),
        (b"max_tokens is not known here", lambda b: sized(b) > 0, "json_schema"),
    ],
)
def test_a_weak_provider_is_asked_for_less(fake, words, refuses, ends):
    def script(entry, _):
        if refuses(entry["body"]):
            return answered(400, words)
        return answered(200, openai_reply("{}"))

    fake.script = script
    assert through_generic(fake, calls=3).text == "{}"
    # The two later questions are asked in the way that worked.
    assert len(fake.requests) <= 1 + MAX_STEPS + 2
    last = fake.requests[-3:]
    assert [r["body"] for r in last] == [last[0]["body"]] * 3
    assert mode(last[0]["body"]) == ends
    task = last[0]["body"]["messages"][1]["content"]
    assert ('JSON schema:\n{"type":"object"}' in task) == (ends != "json_schema")


def mode(body):
    return body.get("response_format", {}).get("type", "none")


def sized(body):
    return max(body.get("max_tokens", 0), body.get("max_completion_tokens", 0))


@pytest.mark.parametrize("status", [400, 422])
def test_a_provider_that_refuses_everything_is_left_after_a_few_steps(fake, status):
    fake.script = lambda *_: answered(status, b"CANARY")
    with pytest.raises(RunError) as caught:
        through_generic(fake)
    assert caught.value.code == "internal"
    assert len(fake.requests) <= 1 + MAX_STEPS


@pytest.mark.parametrize(
    ("status", "data", "code"),
    [
        (400, b"API key not valid", "key_refused"),
        (401, b"", "key_refused"),
        (400, b"maximum context length is 8192 tokens", "too_long"),
        (404, b"", "internal"),
        (302, b"", "provider_down"),
    ],
)
def test_other_faults_are_not_asked_again(fake, status, data, code):
    fake.script = lambda *_: answered(status, data)
    with pytest.raises(RunError) as caught:
        through_generic(fake)
    assert caught.value.code == code
    assert len(fake.requests) == 1


def test_named_providers_do_not_step(fake):
    fake.script = lambda *_: (400, {}, b"unknown response_format")
    with pytest.raises(RunError):
        ask(ALL["openai"], fake.url)
    assert len(fake.requests) == 1


def test_calls_at_the_same_time_step_once(fake):
    def script(entry, _):
        if mode(entry["body"]) == "json_schema":
            return answered(400, b"response_format")
        return answered(200, openai_reply("{}"))

    fake.script = script
    fake.delay = 0.2

    async def go():
        async with new_http_client() as http:
            caller = Caller(http, replace(CUSTOM, base_url=fake.url), KEY, "m", sleep=_nap)
            return await asyncio.gather(*(caller.ask(CALL) for _ in range(2)))

    asyncio.run(go())
    assert [mode(r["body"]) for r in fake.requests[2:]] == ["json_object"] * 2


@pytest.mark.parametrize("count", [10**4000, -1, True, "5", 1.5, None])
def test_odd_token_counts_do_no_harm(fake, count):
    data = {"choices": [{"message": {"content": "{}"}}]}
    data["usage"] = {"prompt_tokens": count, "completion_tokens": count}
    fake.script = lambda *_: answered(200, json.dumps(data).encode())
    result = through_generic(fake)
    assert 0 <= result.input_miss <= 10**9
    assert 0 <= result.output <= 10**9


def test_a_local_model_is_never_sent_through_the_proxy(fake, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    result = ask(ALL["openai"], fake.url)
    assert result.output == 200
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("url", "direct"),
    [
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:8000/v1", True),
        ("http://[::1]:8000/v1", True),
        ("http://10.1.2.3:8000/v1", True),
        ("http://192.168.0.7/v1", True),
        ("http://ollama:11434/v1", True),
        ("http://gpu.lan/v1", True),
        ("https://api.openai.com/v1", False),
        ("https://models.example.org/v1", False),
    ],
)
def test_the_proxy_is_used_only_for_the_internet(monkeypatch, url, direct):
    monkeypatch.setenv("HTTPS_PROXY", "http://egress.example.org:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://egress.example.org:3128")
    client = new_http_client()
    chosen = client._transport_for_url(httpx.URL(url))
    assert (chosen is client._transport) is direct
    asyncio.run(client.aclose())


def test_a_call_limit_holds_on_a_client_that_waits_longer(fake):
    fake.delay = 2

    async def go():
        async with new_http_client(600) as http:
            custom = replace(CUSTOM, base_url=fake.url)
            await Caller(http, custom, KEY, "m-1", call_seconds=0.3, sleep=_nap).ask(CALL)

    with pytest.raises(LostCall):
        asyncio.run(go())


AI4EOSC = load().get("ai4eosc").provider()


def sse(*events, done=True):
    lines = [f"data: {json.dumps(e)}\n\n" for e in events]
    if done:
        lines.append("data: [DONE]\n\n")
    return 200, {"content-type": "text/event-stream"}, "".join(lines).encode()


def part(text=None, finish=None):
    return {"choices": [{"delta": {"content": text} if text else {}, "finish_reason": finish}]}


USAGE = {"choices": [], "usage": {"prompt_tokens": 7463, "completion_tokens": 638}}


def test_ai4eosc_is_asked_as_its_server_takes_it(fake):
    ask(AI4EOSC, fake.url)
    body = fake.requests[0]["body"]
    assert fake.requests[0]["path"] == "/chat/completions"
    assert body["temperature"] == 0
    # Its Mistral server refuses response_format, so the schema is in the prompt.
    assert "response_format" not in body
    assert "fit this JSON schema" in body["messages"][-1]["content"]
    assert "thinking" not in body


def test_a_streamed_answer_is_put_together(fake):
    fake.script = lambda *_: sse(part('{"a": '), part('"b"}'), part(finish="stop"), USAGE)
    result = ask(AI4EOSC, fake.url)
    assert result.text == '{"a": "b"}'
    assert (result.input_miss, result.output, result.cut_short) == (7463, 638, False)
    body = fake.requests[0]["body"]
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}


def test_a_streamed_answer_that_ran_out_is_seen(fake):
    fake.script = lambda *_: sse(part("{"), part(finish="length"))
    assert ask(AI4EOSC, fake.url).cut_short is True


def test_a_streamed_refusal_is_seen(fake):
    refused = {"choices": [{"delta": {"refusal": "No."}, "finish_reason": "stop"}]}
    fake.script = lambda *_: sse(refused)
    assert ask(AI4EOSC, fake.url).declined is True


def test_a_stream_that_is_cut_is_lost(fake):
    fake.script = lambda *_: sse(part('{"a"'), done=False)
    with pytest.raises(LostCall) as caught:
        ask(AI4EOSC, fake.url)
    assert caught.value.error.code == "provider_down"
    assert len(fake.requests) == 1  # It may have been paid for, so it is not asked again.


def test_a_service_that_ignores_stream_is_read_as_usual(fake):
    result = ask(AI4EOSC, fake.url)
    assert result.text
    assert fake.requests[0]["body"]["stream"] is True


def test_other_services_are_not_streamed(fake):
    ask(KNOWN["api.deepseek.com"], fake.url)
    assert fake.requests[0]["body"]["stream"] is False
    assert "stream_options" not in fake.requests[0]["body"]


def embed(provider, url, texts, *, embed_model="org/embed-1"):
    async def go():
        async with new_http_client() as http:
            chosen = replace(provider, base_url=url, embed_model=embed_model)
            caller = Caller(http, chosen, KEY, "m-1", sleep=_nap)
            return await caller.embed(texts)

    return asyncio.run(go())


def test_embeddings_come_in_batches_of_ten_and_in_order(fake):
    texts = [f"text number {i}" for i in range(70)]
    found = embed(AI4EOSC, fake.url, texts)
    assert EMBED_BATCH == 10
    assert [len(r["body"]["input"]) for r in fake.requests] == [10] * 7
    assert {r["path"] for r in fake.requests} == {"/embeddings"}
    assert fake.requests[0]["body"]["model"] == "org/embed-1"
    assert fake.requests[0]["body"]["encoding_format"] == "float"
    assert fake.requests[0]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert found.vectors == [vector(t) for t in texts]
    assert found.tokens == 700


def test_a_long_answer_of_vectors_is_read(fake):
    def script(entry, _):
        rows = [{"index": i, "embedding": [0.123456789] * 12_000} for i in range(3)]
        return 200, {}, json.dumps({"data": rows}).encode()

    fake.script = script
    found = embed(AI4EOSC, fake.url, ["a", "b", "c"])
    assert len(found.vectors) == 3
    assert found.tokens == 0


@pytest.mark.parametrize(
    "data",
    [
        {"data": [{"index": 0, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 0, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": [1.0, 2.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": ["x"]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": [float("nan")]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": 5, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0]}, {"index": True, "embedding": [1.0]}]},
        {"data": [{"index": 0, "embedding": []}, {"index": 1, "embedding": []}]},
        {"data": "nothing"},
        [1, 2],
    ],
)
def test_odd_vectors_are_lost(fake, data):
    fake.script = lambda *_: (200, {}, json.dumps(data).encode())
    with pytest.raises(LostCall):
        embed(AI4EOSC, fake.url, ["a", "b"])


def test_only_a_provider_with_an_embedding_model_finds_passages(fake):
    with pytest.raises(RunError):
        embed(AI4EOSC, fake.url, ["a"], embed_model=None)
    assert fake.requests == []


def test_an_unsafe_embedding_model_is_refused():
    unsafe = replace(CUSTOM, base_url="https://x.example.org", embed_model="a//b")
    with pytest.raises(RunError):
        Caller(None, unsafe, KEY, "m-1")
