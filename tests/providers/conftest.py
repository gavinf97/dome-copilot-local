"""Helpers for the provider tests. The fake and no_proxy fixtures are in tests/conftest.py."""

import asyncio

from dome_copilot.providers.caller import Provider, new_http_client

KEY = "sk-" + "canary-" * 3
DOWN = "http://127.0.0.1:9"


async def nap(_: float) -> None:
    return None


def run(make):
    """Runs `make(http)` with a fresh client, as one run of the app would."""

    async def go():
        async with new_http_client() as http:
            return await make(http)

    return asyncio.run(go())


def ollama_provider(url: str, **over) -> Provider:
    values = {
        "json_mode": "json_schema",
        "tokens_field": "num_predict",
        "body": {"keep_alive": "10m", "options": {"temperature": 0}},
        "generic": True,
    }
    return Provider("ollama", "Ollama", "ollama", url, **(values | over))
