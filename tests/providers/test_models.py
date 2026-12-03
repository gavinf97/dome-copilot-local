import time

import pytest

from dome_copilot.core.errors import RunError
from dome_copilot.providers.models import context_of, list_models

from .conftest import DOWN, KEY, run


def listed(kind, url, key="", **options):
    return run(lambda http: list_models(http, kind, url, key, **options))


def test_an_openai_style_list(fake):
    fake.models = [
        {"id": "zeta", "context_length": 200_000},
        {"id": "Alpha", "context_window": 64_000},
        {"id": "mid", "max_model_len": 32_768},
        {"id": "mid"},
        {"id": "plain"},
        {"id": 5},
        "nonsense",
    ]
    found = listed("openai", fake.url, KEY)
    assert [m.id for m in found.models] == ["Alpha", "mid", "plain", "zeta"]
    assert found.find("zeta").context_tokens == 200_000
    assert found.find("Alpha").context_tokens == 64_000
    assert found.find("mid").context_tokens == 32_768
    assert found.find("plain").context_tokens is None
    request = fake.gets[0]
    assert request["path"] == "/models"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in request["path"]


def test_no_key_sends_no_header(fake):
    listed("openai", fake.url)
    assert "Authorization" not in fake.gets[0]["headers"]


def test_anthropic_takes_its_own_headers(fake):
    listed("openai", fake.url, KEY, adapter="anthropic")
    request = fake.gets[0]
    assert request["path"] == "/models?limit=1000"
    assert request["headers"]["x-api-key"] == KEY
    assert "anthropic-version" in {k.lower() for k in request["headers"]}
    assert "Authorization" not in request["headers"]


def test_an_ollama_list(fake):
    fake.ollama_models = ["qwen3:8b", "gemma4"]
    found = listed("ollama", fake.url)
    assert [m.id for m in found.models] == ["gemma4", "qwen3:8b"]
    assert fake.gets[0]["path"] == "/api/tags"


def test_names_a_call_cannot_use_are_counted(fake):
    fake.models = [{"id": "../models/x.gguf"}, {"id": "good"}]
    found = listed("openai", fake.url)
    assert [m.id for m in found.models] == ["good"]
    assert found.skipped == 1


def test_where_services_put_the_context():
    assert context_of({"meta": {"n_ctx_train": 131072}}) == 131072
    assert context_of({"top_provider": {"context_length": 8000}}) == 8000
    assert context_of({"max_input_tokens": 1_000_000}) == 1_000_000
    assert context_of({"context_length": True}) is None
    assert context_of({"context_length": -4}) is None


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "key_refused"),
        (403, "key_refused"),
        (404, "internal"),
        (429, "quota"),
        (500, "provider_down"),
    ],
)
def test_faults(fake, status, code):
    fake.get_script = lambda _: (status, {}, b"CANARY")
    with pytest.raises(RunError) as caught:
        listed("openai", fake.url, KEY)
    assert caught.value.code == code
    assert "CANARY" not in caught.value.message
    assert KEY not in caught.value.message


@pytest.mark.parametrize("body", [b"not json", b"{}", b'{"data": 3}', b"[1, 2"])
def test_a_list_that_cannot_be_read(fake, body):
    fake.get_script = lambda _: (200, {}, body)
    with pytest.raises(RunError) as caught:
        listed("openai", fake.url)
    assert caught.value.code == "internal"


def test_a_server_that_is_down():
    with pytest.raises(RunError) as caught:
        listed("ollama", DOWN, local=True)
    assert caught.value.code == "provider_down"
    assert DOWN in caught.value.message


def test_a_slow_list_times_out(fake):
    def slow(_):
        time.sleep(1.5)

    fake.get_script = slow
    with pytest.raises(RunError) as caught:
        listed("openai", fake.url, seconds=0.3)
    assert "0.3 seconds" in caught.value.message


def test_a_service_without_a_list():
    with pytest.raises(RunError):
        listed("none", "https://api.example.org")
