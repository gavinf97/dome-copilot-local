"""TEMPORARY: the list of providers the page offers, until providers.yml takes its place.

The providers pass replaces this module with `providers.yml` and its loader. Until then the list is
built from KNOWN_PROVIDERS and CUSTOM in caller.py, plus Ollama and LM Studio on this computer
through their OpenAI-compatible addresses. Each entry has the keys of the `/api/providers` answer
in docs/local-api.md: id, label, adapter, base_url, key, key_url, local, notes, and key_env, the
environment variable that can hold its key.
"""

from typing import Any

from ..envnames import key_env_name
from .caller import CUSTOM, KNOWN_PROVIDERS

# Where a person makes a key, for the companies in KNOWN_PROVIDERS.
KEY_URLS = {
    "openai": "https://platform.openai.com/api-keys",
    "anthropic": "https://console.anthropic.com/settings/keys",
    "gemini": "https://aistudio.google.com/apikey",
    "mistral": "https://console.mistral.ai/api-keys",
    "deepseek": "https://platform.deepseek.com/api_keys",
}
ON_THIS_COMPUTER = "Runs on your computer, so the paper stays on it."

LOCAL: list[dict[str, Any]] = [
    {
        "id": "ollama",
        "label": "Ollama",
        "base_url": "http://localhost:11434/v1",
        "notes": ON_THIS_COMPUTER,
    },
    {
        "id": "lmstudio",
        "label": "LM Studio",
        "base_url": "http://localhost:1234/v1",
        "notes": ON_THIS_COMPUTER,
    },
]


def _entry(
    provider_id: str,
    label: str,
    adapter: str,
    base_url: str,
    key: str,
    *,
    local: bool = False,
    notes: str = "",
) -> dict[str, Any]:
    return {
        "id": provider_id,
        "label": label,
        # caller.py names the OpenAI style "openai". The page and providers.yml call it this.
        "adapter": "anthropic" if adapter == "anthropic" else "openai_compatible",
        "base_url": base_url,
        "key": key,
        "key_url": KEY_URLS.get(provider_id, ""),
        "local": local,
        "notes": notes,
        "key_env": key_env_name(provider_id),
    }


def providers() -> list[dict[str, Any]]:
    """The companies first, then the models on this computer, then a typed address."""
    found = [
        _entry(p.id, p.label, p.adapter, p.base_url, "required") for p in KNOWN_PROVIDERS.values()
    ]
    found += [
        _entry(p["id"], p["label"], "openai", p["base_url"], "none", local=True, notes=p["notes"])
        for p in LOCAL
    ]
    found.append(
        _entry(
            CUSTOM.id,
            "Custom address",
            CUSTOM.adapter,
            "",
            "optional",
            notes="Any OpenAI-compatible address.",
        )
    )
    return found
