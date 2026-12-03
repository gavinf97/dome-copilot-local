"""The real services behind the page, with every model played by tests/fake_provider.py."""

import asyncio
import socket

import pytest

from dome_copilot.core.fields import NULL_TEXT, PATHS
from dome_copilot.entry import validate
from dome_copilot.envnames import key_env_name
from dome_copilot.providers import catalog_stub
from dome_copilot.server.services import Answer, ModelChoice, RunInfo, RunRequest, ServiceError
from dome_copilot.server.settings import MemoryKeys, SettingsStore
from dome_copilot.server.wiring import RealServices

from ..make_pdf import paper
from .conftest import make_client, pdf

KEY = "sk-typed-0123456789"


def header(entry, name):
    return {k.lower(): v for k, v in entry["headers"].items()}.get(name)


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_the_catalogue_has_the_companies_the_local_models_and_a_typed_address():
    found = {p["id"]: p for p in catalog_stub.providers()}
    assert len(found) == len(catalog_stub.providers())
    assert {"openai", "anthropic", "ollama", "lmstudio", "custom"} <= set(found)
    assert found["ollama"]["base_url"] == "http://localhost:11434/v1"
    assert found["lmstudio"]["base_url"] == "http://localhost:1234/v1"
    assert found["ollama"]["key"] == "none"
    assert found["ollama"]["local"] is True
    assert found["openai"]["key"] == "required"
    assert found["anthropic"]["adapter"] == "anthropic"
    assert found["custom"]["key"] == "optional"
    assert found["custom"]["base_url"] == ""
    for entry in found.values():
        assert entry["key_env"] == key_env_name(entry["id"])


def test_one_rule_names_the_key_variable_for_show_and_for_use(tmp_path, monkeypatch):
    assert key_env_name("openai") == "DOME_COPILOT_KEY_OPENAI"
    assert key_env_name("lm-studio") == "DOME_COPILOT_KEY_LM_STUDIO"
    assert key_env_name("vllm.local") == "DOME_COPILOT_KEY_VLLM_LOCAL"
    monkeypatch.setenv("DOME_COPILOT_KEY_LM_STUDIO", KEY)
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    store.provider_ids = lambda: ["lm-studio", "openai"]
    assert store.key_for("lm-studio") == KEY
    assert store.public()["keysSet"] == ["lm-studio"]


def test_a_saved_key_comes_before_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DOME_COPILOT_KEY_OPENAI", "sk-from-the-environment")
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    assert store.key_for("openai") == "sk-from-the-environment"
    store.update({"keys": {"openai": KEY}})
    assert store.key_for("openai") == KEY


def test_the_registry_address_can_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_URL", "http://localhost:8080")
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    assert store.public()["registryUrl"] == "http://localhost:8080"
    store.update({"registryUrl": "https://registry.dome-ml.org"})
    assert store.registry_url() == "https://registry.dome-ml.org"


def test_a_key_typed_for_a_run_comes_before_the_saved_one(services, store):
    store.update({"keys": {"openai": "sk-saved-0123456789"}})
    with make_client(services, store) as client:
        form = {"provider": "openai", "model": "gpt-5.1", "key": KEY}
        response = client.post("/api/runs", data=form, files=[("pdf", ("p.pdf", pdf()))])
        assert response.status_code == 200, response.text
        assert services.runs[-1].choice.key == KEY
        form.pop("key")
        client.post("/api/runs", data=form, files=[("pdf", ("p.pdf", pdf()))])
        assert services.runs[-1].choice.key == "sk-saved-0123456789"


def test_models_are_read_from_the_provider(fake):
    names = asyncio.run(RealServices().list_models("custom", fake.url, KEY))
    assert names == ["m-1", "m-2"]
    asked = fake.requests[-1]
    assert asked["path"] == "/models"
    assert header(asked, "authorization") == f"Bearer {KEY}"


def test_a_refused_key_or_a_silent_provider_is_said_plainly(fake):
    fake.listing = (401, {"content-type": "application/json"}, b'{"error": "secret words"}')
    with pytest.raises(ServiceError, match="did not accept your key") as refused:
        asyncio.run(RealServices().list_models("custom", fake.url, KEY))
    assert "secret words" not in refused.value.message
    fake.listing = (404, {}, b"")
    assert asyncio.run(RealServices().list_models("custom", fake.url, KEY)) == []
    with pytest.raises(ServiceError, match="not answering"):
        asyncio.run(
            RealServices().list_models("ollama", f"http://127.0.0.1:{closed_port()}/v1", "")
        )


def test_a_probe_says_the_model_answers(fake):
    choice = ModelChoice("custom", "m-1", fake.url, KEY)
    found = asyncio.run(RealServices().probe(choice))
    assert found.ok is True
    assert found.reachable is True
    assert found.key_accepted is True
    assert found.json_mode is True
    assert len([r for r in fake.requests if r["path"].endswith("/chat/completions")]) == 1


def test_a_probe_reports_a_refused_key_and_a_silent_address(fake):
    fake.script = lambda entry, number: (401, {}, b'{"error": "bad api key"}')
    found = asyncio.run(RealServices().probe(ModelChoice("custom", "m-1", fake.url, KEY)))
    assert (found.ok, found.reachable, found.key_accepted) == (False, True, False)
    silent = ModelChoice("ollama", "m-1", f"http://127.0.0.1:{closed_port()}/v1")
    found = asyncio.run(RealServices().probe(silent))
    assert (found.ok, found.reachable) == (False, False)


def test_a_run_drafts_with_the_key_of_the_run(fake):
    events = []

    async def emit(event):
        events.append(event)

    request = RunRequest("r1", ModelChoice("custom", "m-1", fake.url, KEY), "1", [paper()])
    asyncio.run(RealServices().start_run(request, emit))
    assert events[-1]["type"] == "done", events[-1]
    assert len([e for e in events if e["type"] == "answer"]) == len(PATHS)
    calls = [r for r in fake.requests if r["path"].endswith("/chat/completions")]
    assert calls
    assert all(header(r, "authorization") == f"Bearer {KEY}" for r in calls)


def test_a_bad_run_request_is_a_plain_sentence():
    request = RunRequest("r1", ModelChoice("custom", "m-1", "ftp://example.org"), "2", [paper()])

    async def emit(event):
        raise AssertionError("nothing is sent")

    with pytest.raises(ServiceError):
        asyncio.run(RealServices().start_run(request, emit))


def test_export_makes_a_document_that_fits_the_schema():
    answers = [
        Answer(path, NULL_TEXT if number % 3 else f"Answer {number}", "a quote", 2, 0, True)
        for number, path in enumerate(PATHS)
    ]
    answers[0] = Answer(PATHS[0], "Edited by a person", "a quote", 2, 0, True, edited=True)
    run = RunInfo(provider="custom", model="m-1", prompt_version="p-2")
    done = asyncio.run(RealServices().export(answers, {"title": "A paper", "doi": "10.1/x"}, run))
    validate(done.entry)
    assert done.entry["publication"]["title"] == "A paper"
    assert done.entry["dataset"]["provenance"] == "Edited by a person"
    assert done.evidence["fields"][PATHS[0]]["quote"] is None
    assert done.evidence["fields"][PATHS[0]]["edited"] is True
    assert "# DOME Copilot draft: A paper" in done.report
