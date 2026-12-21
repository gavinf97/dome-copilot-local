"""The real services behind the page, with every model played by tests/fake_provider.py."""

import asyncio
import socket

import pytest

from dome_copilot.core.fields import NULL_TEXT, PATHS
from dome_copilot.draft import version as library_version
from dome_copilot.entry import validate
from dome_copilot.envnames import key_env_name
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
    listed = RealServices().list_providers()
    found = {p["id"]: p for p in listed}
    assert len(found) == len(listed)
    assert {"openai", "anthropic", "ollama", "ollama-v1", "lmstudio", "custom"} <= set(found)
    assert found["ollama"]["base_url"] == "http://localhost:11434"
    assert found["ollama"]["adapter"] == "ollama"
    assert found["ollama-v1"]["base_url"] == "http://localhost:11434/v1"
    assert found["ollama-v1"]["adapter"] == "openai_compatible"
    assert found["lmstudio"]["base_url"] == "http://localhost:1234/v1"
    assert found["ollama"]["key"] == "none"
    assert found["ollama"]["local"] is True
    assert found["openai"]["key"] == "required"
    assert found["anthropic"]["adapter"] == "anthropic"
    assert found["custom"]["key"] == "optional"
    assert found["custom"]["base_url"] == ""
    for entry in found.values():
        assert entry["key_env"] == key_env_name(entry["id"])
        assert set(entry) == {
            "id", "label", "adapter", "base_url", "key", "key_url", "local", "notes", "key_env",
            "main", "open_list", "lists", "models", "logo",
        }  # fmt: skip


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
    fake.models = [{"id": "m-2"}, {"id": "m-1"}]
    names = asyncio.run(RealServices().list_models("custom", fake.url, KEY))
    assert names == ["m-1", "m-2"]
    asked = fake.gets[-1]
    assert asked["path"] == "/models"
    assert header(asked, "authorization") == f"Bearer {KEY}"


def test_ollama_models_come_from_its_own_list(fake):
    fake.ollama_models = ["gemma4", "qwen3:8b"]
    # An address saved with Ollama's /v1 path still reaches its native list.
    names = asyncio.run(RealServices().list_models("ollama", f"{fake.url}/v1", ""))
    assert names == ["gemma4", "qwen3:8b"]
    assert fake.gets[-1]["path"] == "/api/tags"


def test_a_refused_key_or_a_silent_provider_is_said_plainly(fake):
    refused_reply = (401, {"content-type": "application/json"}, b'{"error": "secret words"}')
    fake.get_script = lambda entry: refused_reply
    with pytest.raises(ServiceError, match="did not accept the key") as refused:
        asyncio.run(RealServices().list_models("custom", fake.url, KEY))
    assert "secret words" not in refused.value.message
    fake.get_script = lambda entry: (404, {}, b"")
    assert asyncio.run(RealServices().list_models("custom", fake.url, KEY)) == []
    with pytest.raises(ServiceError, match="Nothing is answering") as silent:
        asyncio.run(
            RealServices().list_models("ollama", f"http://127.0.0.1:{closed_port()}/v1", "")
        )
    assert silent.value.status == 502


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


def test_a_probe_gives_the_context_within_the_limit_and_the_run_asks_the_way_that_worked(fake):
    services = RealServices()
    found = asyncio.run(services.probe(ModelChoice("ollama", "m-1", fake.url)))
    assert (found.ok, found.json_mode, found.context_size) == (True, True, 131072)
    capped = asyncio.run(services.probe(ModelChoice("ollama", "m-1", fake.url, cap=16384)))
    assert capped.context_size == 16384
    assert {r["path"] for r in fake.requests} == {"/api/chat", "/api/show"}
    assert found.message == "m-1 answered with a JSON schema."


def ollama_run(fake, mode="large", cap=None):
    events = []

    async def emit(event):
        events.append(event)

    choice = ModelChoice("ollama", "m-1", fake.url, cap=cap)
    asyncio.run(RealServices().start_run(RunRequest("r1", choice, mode, [paper()]), emit))
    return events


def test_a_paper_that_fits_runs_as_asked_through_the_native_ollama_api(fake):
    events = ollama_run(fake, "small")
    assert events[-1]["type"] == "done", events[-1]
    chats = [r for r in fake.requests if r["path"] == "/api/chat"]
    assert chats
    assert all(r["body"]["options"]["num_ctx"] >= 4096 for r in chats)
    assert not [e for e in events if e["type"] == "error"]


def test_a_paper_with_little_room_is_drafted_one_section_at_a_time(fake):
    # The paper of make_pdf needs about 8,600 tokens a section and 16,300 for all answers.
    fake.context_length = 12_000
    events = ollama_run(fake)
    notes = [e for e in events if e["type"] == "error"]
    assert notes[0]["fatal"] is False
    assert "one section at a time" in notes[0]["message"]
    started = next(e for e in events if e["type"] == "started")
    assert started["promptVersion"] == library_version("small")
    assert events[-1]["type"] == "done", events[-1]


def test_a_paper_longer_than_the_model_takes_is_read_in_passages(fake):
    # A typed address with no embedding model finds the passages by their words.
    fake.models = [{"id": "m-1", "object": "model", "context_window": 16_000}]
    from ..test_mode_short_context import long_text

    text = long_text(600)
    events = []

    async def emit(event):
        events.append(event)

    choice = ModelChoice("custom", "m-1", fake.url, KEY)
    request = RunRequest("r1", choice, "large", [], text=text)
    asyncio.run(RealServices().start_run(request, emit))
    notes = [e for e in events if e["type"] == "error"]
    assert notes[0]["fatal"] is False
    assert "passages" in notes[0]["message"]
    started = next(e for e in events if e["type"] == "started")
    assert started["promptVersion"] == library_version("short-context")
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages[:2] == ["reading", "indexing"]
    assert not any(r["path"].endswith("/embeddings") for r in fake.requests)
    assert events[-1]["type"] == "done", events[-1]


def test_a_paper_that_does_not_fit_is_refused_with_its_size(fake):
    with pytest.raises(ServiceError, match="choose a model with a longer context"):
        ollama_run(fake, cap=4096)
    assert not [r for r in fake.requests if r["path"] == "/api/chat"]


def test_the_ollama_context_limit_is_saved_and_given_to_its_runs(services, store):
    from dome_copilot.server.settings import BadSettings

    for bad in (100, "16384", True, 10**9):
        with pytest.raises(BadSettings):
            store.update({"contextCap": bad})
    assert store.update({"contextCap": 16384})["contextCap"] == 16384
    with make_client(services, store) as client:
        for provider, cap in (("ollama", 16384), ("openai", None)):
            form = {"provider": provider, "model": "m-1", "key": KEY}
            response = client.post("/api/runs", data=form, files=[("pdf", ("p.pdf", pdf()))])
            assert response.status_code == 200, response.text
            assert services.runs[-1].choice.cap == cap
        form = {"provider": "ollama", "model": "m-1", "contextCap": "8192"}
        client.post("/api/runs", data=form, files=[("pdf", ("p.pdf", pdf()))])
        assert services.runs[-1].choice.cap == 8192
        form["contextCap"] = "12"
        response = client.post("/api/runs", data=form, files=[("pdf", ("p.pdf", pdf()))])
        assert response.status_code == 400
    assert store.update({"contextCap": None})["contextCap"] is None


def test_resolve_uses_the_shared_lookup_and_the_open_text(monkeypatch):
    from dome_copilot.server import wiring

    found = {
        "title": "Marbles",
        "authors": "Ada Example",
        "journal": "Journal of Tests",
        "year": "2024",
        "doi": "10.1000/known",
        "pmid": "",
        "pmcid": "PMC7654321",
        "source": "CrossRef",
    }
    monkeypatch.setattr(
        wiring.lookup, "publication", lambda given: found if "known" in given else None
    )
    monkeypatch.setattr(
        wiring.fulltext,
        "open_paper",
        lambda pmcid, doi: wiring.fulltext.OpenPaper(
            "Text.", "Europe PMC", "https://creativecommons.org/licenses/by/4.0/"
        ),
    )
    asked = []

    def access(pmcid, pmid, doi):
        asked.append((pmcid, pmid, doi))
        return wiring.openaccess.Access(True, "cc by", True, pmcid)

    monkeypatch.setattr(wiring.openaccess, "access", access)
    resolved = asyncio.run(RealServices().resolve(" 10.1000/known "))
    assert resolved.publication["journal"] == "Journal of Tests"
    assert "source" not in resolved.publication
    assert (resolved.text, resolved.source) == ("Text.", "Europe PMC")
    assert asked == [("PMC7654321", "", "10.1000/known")]
    assert (resolved.licence, resolved.open_access, resolved.open_pdf) == ("CC BY 4.0", True, True)
    assert resolved.licence_url == "https://creativecommons.org/licenses/by/4.0/"
    with pytest.raises(ServiceError) as caught:
        asyncio.run(RealServices().resolve("10.1000/other"))
    assert caught.value.status == 404
    with pytest.raises(ServiceError):
        asyncio.run(RealServices().resolve("not an identifier"))


def test_a_service_with_an_open_list_gives_its_models_without_a_key(monkeypatch):
    asked = []

    async def listed(self, provider, base_url, key):
        asked.append((provider, key))
        return ["a/model"]

    monkeypatch.setattr(RealServices, "list_models", listed)
    with make_client(RealServices()) as client:
        found = client.post("/api/models", json={"provider": "openrouter"})
        refused = client.post("/api/models", json={"provider": "deepseek"})
        probe = client.post("/api/probe", json={"provider": "openrouter", "model": "a/model"})
    assert found.json() == {"models": ["a/model"]}
    assert (refused.status_code, probe.status_code) == (400, 400)
    assert asked == [("openrouter", "")]
