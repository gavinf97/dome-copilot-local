import json

import pytest

from dome_copilot.core.errors import RunError
from dome_copilot.providers import ollama
from dome_copilot.providers.caller import Call, Style
from dome_copilot.providers.ollama import OllamaCaller, context_size

from ..fake_provider import ollama_reply, ollama_show
from .conftest import DOWN, KEY, nap, ollama_provider, run

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}}


def call(paper_chars: int = 3000, max_tokens: int = 4000) -> Call:
    return Call("system words", "p" * paper_chars, "task words", SCHEMA, max_tokens)


def ask(url, the_call, *, key="", thinking=False, cap=None, provider=None):
    async def make(http):
        caller = OllamaCaller(
            http,
            provider or ollama_provider(url),
            key,
            "m-1",
            thinking=thinking,
            cap=cap,
            sleep=nap,
        )
        return [await caller.ask(the_call), caller]

    return run(make)


def chats(fake):
    return [r for r in fake.requests if r["path"] == "/api/chat"]


def test_the_request_sets_the_context_and_the_schema(fake):
    result, _ = ask(fake.url, call())
    assert result.text
    shows = [r for r in fake.requests if r["path"] == "/api/show"]
    assert [s["body"] for s in shows] == [{"model": "m-1"}]
    body = chats(fake)[0]["body"]
    assert body["model"] == "m-1"
    assert body["stream"] is False
    assert body["format"] == SCHEMA
    assert body["keep_alive"] == "10m"
    assert body["truncate"] is False
    assert body["shift"] is False
    assert body["think"] is False
    options = body["options"]
    assert options["temperature"] == 0
    assert options["num_ctx"] % 1024 == 0
    assert options["num_ctx"] >= 4096
    assert options["num_predict"] == 4000
    assert body["messages"][0] == {"role": "system", "content": "system words"}
    user = body["messages"][1]["content"]
    assert user.startswith("p" * 3000)
    assert 'JSON schema:\n{"type":"object"' in user
    assert "Authorization" not in chats(fake)[0]["headers"]


def test_the_context_follows_the_paper(fake):
    ask(fake.url, call(3000))
    ask(fake.url, call(90_000))
    small, large = (c["body"]["options"]["num_ctx"] for c in chats(fake))
    assert 4096 <= small <= 8192  # 3,000 characters and 4,000 tokens of answer
    assert large > 30_000
    assert large <= 131072


def test_a_paper_too_long_for_the_model_is_not_sent(fake):
    fake.context_length = 8192
    with pytest.raises(RunError) as caught:
        ask(fake.url, call(60_000))
    assert caught.value.code == "too_long"
    assert chats(fake) == []


def test_the_answer_shrinks_to_fit_the_model(fake):
    fake.context_length = 16384
    ask(fake.url, call(36_000, max_tokens=12_000))
    options = chats(fake)[0]["body"]["options"]
    assert options["num_ctx"] == 16384
    assert 1500 <= options["num_predict"] < 12_000


def test_a_cap_for_memory_comes_first(fake):
    ask(fake.url, call(30_000, max_tokens=12_000), cap=20_000)
    assert chats(fake)[0]["body"]["options"]["num_ctx"] == 20_000


def test_a_model_without_a_known_context(fake):
    fake.script = lambda e, _: (200, {}, ollama_show(None)) if e["path"] == "/api/show" else None
    ask(fake.url, call(90_000))
    assert chats(fake)[0]["body"]["options"]["num_ctx"] > 30_000


def test_a_model_that_is_not_pulled(fake):
    fake.ollama_models = []
    with pytest.raises(RunError) as caught:
        ask(fake.url, call())
    assert caught.value.code == "internal"
    assert "ollama pull" in caught.value.message
    assert chats(fake) == []


def test_out_of_memory_is_said_plainly_and_not_tried_again(fake):
    words = b'{"error": "model requires more system memory (12.0 GiB) than is available (4.0 GiB)"}'
    fake.script = lambda e, _: (500, {}, words) if e["path"] == "/api/chat" else None
    with pytest.raises(RunError) as caught:
        ask(fake.url, call())
    assert caught.value.code == "provider_down"
    assert "memory" in caught.value.message
    assert "12.0" not in caught.value.message
    assert len(chats(fake)) == 1


def test_a_context_fault_is_too_long(fake):
    fake.script = lambda e, _: (
        (400, {}, b'{"error": "input exceeds the context length"}')
        if e["path"] == "/api/chat"
        else None
    )
    with pytest.raises(RunError) as caught:
        ask(fake.url, call())
    assert caught.value.code == "too_long"


def test_a_schema_it_cannot_use_steps_down(fake):
    def script(entry, _):
        if entry["path"] != "/api/chat":
            return None
        if isinstance(entry["body"].get("format"), dict):
            return 500, {}, b'{"error": "failed to load grammar for format"}'
        return None

    fake.script = script
    result, _ = ask(fake.url, call())
    assert result.text
    assert [type(c["body"].get("format")).__name__ for c in chats(fake)] == ["dict", "str"]
    assert chats(fake)[1]["body"]["format"] == "json"


def test_a_model_without_thinking_is_asked_again_without_it(fake):
    def script(entry, _):
        if entry["path"] == "/api/chat" and entry["body"].get("think") is True:
            return 400, {}, b'{"error": "\\"m-1\\" does not support thinking"}'
        return None

    fake.script = script
    result, _ = ask(fake.url, call(), thinking=True)
    assert result.text
    assert [c["body"].get("think") for c in chats(fake)] == [True, False]


def test_a_key_goes_in_the_header_only(fake):
    ask(fake.url, call(), key=KEY)
    request = chats(fake)[0]
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(request["body"])


def test_the_limit_is_asked_for_once_a_run(fake):
    async def make(http):
        caller = OllamaCaller(http, ollama_provider(fake.url), "", "m-1", sleep=nap)
        for _ in range(3):
            await caller.ask(call())

    run(make)
    assert len([r for r in fake.requests if r["path"] == "/api/show"]) == 1
    assert len(chats(fake)) == 3


def test_not_running_names_the_address():
    with pytest.raises(RunError) as caught:
        ask(DOWN, call())
    assert "ollama serve" in caught.value.message


@pytest.mark.parametrize(
    "data",
    [[], {}, {"message": 3}, {"message": {"content": 5}}, {"done": True, "eval_count": -1}],
)
def test_odd_shapes_give_blank_text(data):
    result = ollama.parse(data)
    assert (result.text, result.input_miss, result.output) == ("", 0, 0)


def test_counts_and_cut_answers_are_read():
    data = json.loads(ollama_reply("{}", "length", prompt=500, cached=100))
    result = ollama.parse(data)
    assert (result.input_miss, result.input_hit, result.output) == (500, 100, 200)
    assert result.cut_short
    assert ollama.parse({"message": {"content": "{"}, "done": False}).cut_short


def test_the_modes_of_format():
    provider = ollama_provider("http://localhost:11434")
    bodies = [
        ollama.request(provider, "", "m-1", call(), False, Style(json=n))[2] for n in range(3)
    ]
    assert bodies[0]["format"] == SCHEMA
    assert bodies[1]["format"] == "json"
    assert "format" not in bodies[2]
    url = ollama.request(provider, "", "m-1", call(), None, Style())[0]
    assert url == "http://localhost:11434/api/chat"
    assert "think" not in ollama.request(provider, "", "m-1", call(), None, Style())[2]


def test_context_size_rules():
    assert context_size(call(0, 100), None) == (4096, 100)
    size, predict = context_size(call(30_000, 12_000), 131072)
    assert size % 1024 == 0
    assert predict == 12_000
    with pytest.raises(RunError):
        context_size(call(30_000, 12_000), 8000)
    assert context_size(call(30_000, 12_000), 131072, 16_000)[0] == 16_000


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (404, b'{"error": "model \'x\' not found"}', "internal"),
        (500, b'{"error": "out of memory"}', "provider_down"),
        (500, b'{"error": "cudaMalloc failed"}', "provider_down"),
        (400, b'{"error": "prompt is too long"}', "too_long"),
        (400, b'{"error": "\\"m\\" does not support chat"}', "internal"),
        (401, b'{"error": "unauthorized"}', "key_refused"),
        (429, b"", "quota"),
        (502, b"", "provider_down"),
    ],
)
def test_faults_map_to_codes_without_ollamas_words(status, body, code):
    error = ollama.fault(status, body)
    assert error.code == code
    assert "cudaMalloc" not in error.message


def test_a_server_error_points_to_the_ollama_log():
    error = ollama.fault(500, b'{"error": "something broke inside"}')
    assert error.code == "provider_down"
    assert "Ollama log" in error.message
    assert "something broke" not in error.message
