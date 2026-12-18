import re
from pathlib import Path

import pytest
import yaml

from dome_copilot.providers import address
from dome_copilot.providers.caller import Provider
from dome_copilot.providers.catalog import CATALOGUE, CatalogueError, load, parse
from dome_copilot.resources import data

TEXT = CATALOGUE.read_text(encoding="utf-8")
DOCS = Path(__file__).resolve().parents[2] / "docs" / "models.md"
# The companies of DOME Registry v3 (registry-ws/src/copilot/presets.ts). Perplexity is left out
# because its Sonar chat completions were due to end on 27 September 2026.
V3_PRESETS = {
    "openai", "anthropic", "gemini", "mistral", "xai", "deepseek", "zai", "qwen", "kimi",
    "minimax", "cohere", "openrouter", "groq", "together", "fireworks", "cerebras", "nvidia",
    "huggingface",
}  # fmt: skip
LOCAL = {"ollama", "lmstudio", "llamacpp", "vllm", "jan"}


def first(entry_id: str) -> dict:
    data = yaml.safe_load(TEXT)
    return next(e for e in data["providers"] if e["id"] == entry_id)


def with_change(entry_id: str, **change) -> str:
    data = yaml.safe_load(TEXT)
    for raw in data["providers"]:
        if raw["id"] == entry_id:
            for name, value in change.items():
                if value is None:
                    raw.pop(name, None)
                else:
                    raw[name] = value
    return yaml.safe_dump(data)


def test_the_catalogue_loads():
    catalogue = load()
    ids = {e.id for e in catalogue.entries}
    assert V3_PRESETS | LOCAL | {"custom", "azure", "bedrock", "ai4eosc", "ollama-v1"} == ids
    assert str(catalogue.checked) == "2026-12-02"


def test_every_entry_keeps_the_rules():
    for entry in load().entries:
        if entry.local:
            assert entry.base_url.startswith("http://localhost:"), entry.id
        elif not entry.custom:
            assert entry.base_url.startswith("https://"), entry.id
        if entry.key == "required":
            assert entry.key_url.startswith("https://"), entry.id
        assert "—" not in entry.notes
        assert "–" not in entry.notes
        assert not entry.notes or entry.notes.endswith("."), entry.id


# KNOWN_PROVIDERS of providers.py in DOME Registry v3 at the commit in UPSTREAM.md, frozen here
# when providers.yml took its place. AI4EOSC follows the built-in AI4EOSC model of v3
# (DEFAULT_PROVIDERS, 18 December 2026), whose settings are known to work with its server.
LIFTED = {
    "api.openai.com": Provider(
        "openai", "OpenAI", "openai", "https://api.openai.com/v1",
        tokens_field="max_completion_tokens",
    ),
    "api.anthropic.com": Provider(
        "anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1"
    ),
    "generativelanguage.googleapis.com": Provider(
        "gemini", "Google Gemini", "openai",
        "https://generativelanguage.googleapis.com/v1beta/openai",
    ),
    "api.mistral.ai": Provider(
        "mistral", "Mistral", "openai", "https://api.mistral.ai/v1",
        json_mode="json_object", body={"temperature": 0},
    ),
    "api.deepseek.com": Provider(
        "deepseek", "DeepSeek", "openai", "https://api.deepseek.com", json_mode="json_object"
    ),
    "vllm.cloud.ai4eosc.eu": Provider(
        "ai4eosc", "AI4EOSC", "openai", "https://vllm.cloud.ai4eosc.eu/v1",
        json_mode="none", body={"temperature": 0}, stream=True,
    ),
}  # fmt: skip


def test_the_cloud_profiles_match_those_lifted_from_v3():
    known = load().known_by_host()
    for host, lifted in LIFTED.items():
        ours = known[host]
        same = ("adapter", "base_url", "json_mode", "tokens_field", "body", "generic", "stream")
        assert {n: getattr(ours, n) for n in same} == {n: getattr(lifted, n) for n in same}, host


def test_auto_means_the_profile_that_steps_down():
    catalogue = load()
    assert catalogue.get("groq").provider().generic
    assert not catalogue.get("openai").provider().generic
    ollama = catalogue.get("ollama").provider()
    assert (ollama.adapter, ollama.base_url, ollama.generic) == (
        "ollama",
        "http://localhost:11434",
        True,
    )


def test_addresses_with_parts_to_fill_in():
    catalogue = load()
    azure = catalogue.get("azure")
    assert azure.places == ("resource",)
    assert azure.address(resource="My-Lab") == "https://my-lab.openai.azure.com/openai/v1"
    bedrock = catalogue.get("bedrock").provider(region="eu-west-1")
    assert bedrock.base_url == "https://bedrock-runtime.eu-west-1.amazonaws.com/openai/v1"
    for bad in ("", "a.b", "evil.com/x", "-x"):
        with pytest.raises(address.Refused):
            azure.address(resource=bad)


def test_typed_addresses():
    catalogue = load()
    assert catalogue.get("custom").address("https://llm.example.org/v1/") == (
        "https://llm.example.org/v1"
    )
    with pytest.raises(address.Refused):
        catalogue.get("custom").address("http://llm.example.org/v1")
    assert catalogue.get("ollama").address("http://192.168.1.20:11434") == (
        "http://192.168.1.20:11434"
    )
    # A company with fixed answers has one address, and a typed one changes nothing.
    assert catalogue.get("openai").address("https://api.openai.com/evil") == (
        "https://api.openai.com/v1"
    )
    assert catalogue.get("ai4eosc").address("https://vllm.cloud.ai4eosc.eu/v1") == (
        "https://vllm.cloud.ai4eosc.eu/v1"
    )
    assert catalogue.get("groq").address("https://elsewhere.example.org/v1") == (
        "https://api.groq.com/openai/v1"
    )


def test_suggested_models_have_dates():
    for entry in load().entries:
        if entry.suggested:
            assert entry.suggested.checked.year >= 2026


def test_the_users_guide_names_every_entry():
    text = DOCS.read_text(encoding="utf-8")
    for entry in load().entries:
        if not entry.custom:
            assert entry.label in text, entry.label
    assert not re.search("[–—]", text)


@pytest.mark.parametrize(
    ("entry_id", "change", "words"),
    [
        ("openai", {"label": None}, "missing label"),
        ("openai", {"colour": "red"}, "unknown field"),
        ("openai", {"adapter": "grpc"}, "adapter must be"),
        ("openai", {"json_mode": "xml"}, "json_mode must be"),
        ("openai", {"base_url": "http://api.openai.com/v1"}, "base_url is refused"),
        ("openai", {"base_url": "https://api.openai.com/v1/"}, "plain form"),
        ("openai", {"local": True}, "local must be true exactly"),
        ("ollama", {"local": False}, "local must be true exactly"),
        ("openai", {"extra_body": {"model": "x"}}, "may not set model"),
        ("openai", {"extra_body": {"response_format": {}}}, "may not set response_format"),
        ("ollama", {"extra_body": {"options": {"num_ctx": 2}}}, "num_ctx"),
        ("openai", {"key_url": ""}, "key_url"),
        ("openai", {"key_url": "http://x.example.org"}, "https"),
        ("openai", {"suggested": {"model": "a/../b", "checked": "2026-12-02"}}, "suggested model"),
        ("openai", {"suggested": {"model": "gpt", "checked": "soon"}}, "date"),
        ("openai", {"known": {"models": [], "checked": "2026-12-17"}}, "known models"),
        ("openai", {"known": {"models": ["a/../b"], "checked": "2026-12-17"}}, "known models"),
        ("openai", {"stream": "yes"}, "stream must be true or false"),
        ("ollama", {"stream": True}, "stream goes with the openai adapter"),
        ("openai", {"embed_model": "a/../b"}, "embed_model is not a valid"),
        ("ollama", {"embed_model": "nomic-embed-text"}, "embed_model goes with the openai"),
        ("openai", {"main": "yes"}, "main must be"),
        ("openai", {"tokens_field": "num_predict"}, "num_predict"),
        ("ollama", {"tokens_field": "max_tokens"}, "num_predict"),
        ("anthropic", {"json_mode": "json_object"}, "anthropic adapter"),
        ("anthropic", {"key": "optional"}, "needs a key"),
        ("openai", {"list_models": "ollama"}, "list_models ollama"),
        ("azure", {"base_url": "https://x.openai.azure.com/{resource}"}, "only the host"),
        ("custom", {"base_url": "https://x.example.org"}, "custom entry"),
        ("groq", {"base_url": "https://api.openai.com/v2"}, "same host"),
        ("openai", {"id": "Open AI"}, "id must be"),
        ("openai", {"local": "yes"}, "local must be true or false"),
    ],
)
def test_faults_in_the_catalogue_are_named(entry_id, change, words):
    with pytest.raises(CatalogueError) as caught:
        parse(with_change(entry_id, **change))
    assert words in str(caught.value)


def test_whole_file_faults():
    with pytest.raises(CatalogueError, match="valid YAML"):
        parse("a: [")
    with pytest.raises(CatalogueError, match="nothing else"):
        parse("providers: []")
    data = yaml.safe_load(TEXT)
    data["providers"].append(dict(first("openai")))
    with pytest.raises(CatalogueError, match="used twice"):
        parse(yaml.safe_dump(data))
    data = yaml.safe_load(TEXT)
    data["providers"] = [e for e in data["providers"] if e["id"] != "custom"]
    with pytest.raises(CatalogueError, match="custom"):
        parse(yaml.safe_dump(data))


def test_a_typed_address_fills_the_parts_and_ollama_keeps_its_root():
    catalogue = load()
    azure = catalogue.get("azure")
    assert azure.address("https://my-lab.openai.azure.com/openai/v1") == (
        "https://my-lab.openai.azure.com/openai/v1"
    )
    with pytest.raises(address.Refused):
        azure.address("https://elsewhere.example.org/openai/v1")
    ollama = catalogue.get("ollama")
    assert ollama.address("http://localhost:11434/v1") == "http://localhost:11434"
    assert catalogue.get("ollama-v1").address("") == "http://localhost:11434/v1"


def test_a_provider_is_chosen_by_its_id():
    from dome_copilot.providers import provider_for

    found = provider_for(provider_id="ollama")
    assert (found.adapter, found.base_url) == ("ollama", "http://localhost:11434")
    assert provider_for("http://10.0.0.5:11434", provider_id="ollama").base_url == (
        "http://10.0.0.5:11434"
    )
    with pytest.raises(address.Refused, match="pick one from the list"):
        provider_for(provider_id="nobody")


def test_the_page_offers_the_native_ollama_entry_first():
    # The page selects the first entry on this computer when nothing is saved yet.
    local = [e for e in load().entries if e.local]
    assert (local[0].id, local[0].adapter) == ("ollama", "ollama")
    assert [e.id for e in local].index("ollama-v1") > 0


def test_the_page_shows_a_few_main_providers_and_a_logo_for_each():
    main = [e.id for e in load().entries if e.main]
    assert main == [
        "ollama",
        "lmstudio",
        "openai",
        "anthropic",
        "gemini",
        "openrouter",
        "mistral",
        "deepseek",
        "zai",
    ]
    logos = data("server", "static", "logos")
    for entry_id in main:
        text = logos.joinpath(f"{entry_id}.svg").read_text()
        assert "<svg" in text
        assert "<script" not in text


def test_every_main_provider_online_has_models_to_pick_without_a_key():
    for entry in load().entries:
        if entry.main and not entry.local:
            assert entry.open_list or entry.known, entry.id


def test_ai4eosc_reads_passages_with_its_own_models():
    ai4eosc = load().get("ai4eosc").provider()
    assert (ai4eosc.base_url, ai4eosc.json_mode, ai4eosc.generic) == (
        "https://vllm.cloud.ai4eosc.eu/v1",
        "none",
        False,
    )
    assert ai4eosc.stream is True
    assert ai4eosc.embed_model == "AI4EOSC/Qwen/Qwen3-Embedding-4B"
    assert "AI4EOSC/mistralai/Mistral-Small-3.1-24B-Instruct-2503" in (
        load().get("ai4eosc").known.models
    )
    # No other service streams or has an embedding model yet.
    others = [e for e in load().entries if e.id != "ai4eosc"]
    assert not any(e.stream or e.embed_model for e in others)
