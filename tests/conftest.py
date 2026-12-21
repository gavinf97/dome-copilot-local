import asyncio
from dataclasses import replace
from typing import Any

import pytest

from dome_copilot.draft import Model, draft
from dome_copilot.providers import provider_for
from dome_copilot.providers.catalog import load

from .fake_provider import FakeProvider
from .make_pdf import paper

# The priced model of DOME Registry v3, which has a price in models.json.
PRICED_KEY = "sk-default-canary-000000"
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    """The fake provider is on this computer, and a proxy set for the person must not get it."""
    for name in PROXIES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    """The waits after a blank reply or a provider that is down are cut short in tests."""
    from dome_copilot.core import mode_short_context, run

    monkeypatch.setattr(run, "BUSY_WAITS", (0, 0, 0))
    monkeypatch.setattr(mode_short_context, "DOWN_WAITS", (0, 0, 0))


@pytest.fixture(autouse=True)
def no_keyring(monkeypatch):
    """Keys are kept in memory in tests, so the keyring of this computer is never read."""
    from dome_copilot.providers import keys
    from dome_copilot.server import settings

    monkeypatch.setattr(keys, "default_keys", keys.MemoryKeys)
    monkeypatch.setattr(settings, "default_keys", keys.MemoryKeys)


@pytest.fixture
def fake():
    provider = FakeProvider()
    yield provider
    provider.close()


class Runner:
    """Runs a whole draft in this process, with every provider pointed at the fake one.

    `provider="default"` is the priced DeepSeek model of DOME Registry v3, with a spending limit.
    `own(...)` gives the profile of a known host, as a person who types its address gets.
    """

    def __init__(self, fake: FakeProvider, pipeline: str = "1") -> None:
        self.fake = fake
        self.pipeline = pipeline
        known = load().known_by_host()
        self.known = {k: replace(p, base_url=fake.url) for k, p in known.items()}

    def model(self, provider: str, base: str | None, name: str | None, key: str | None) -> Model:
        if provider == "default":
            deepseek = self.known["api.deepseek.com"]
            return Model(deepseek, "deepseek-flash", PRICED_KEY)
        assert base is not None
        assert name is not None
        return Model(provider_for(base, self.known), name, key or "")

    def run(
        self,
        pdfs: list[bytes] | None = None,
        text: str | None = None,
        key: str | None = None,
        *,
        provider: str = "default",
        baseUrl: str | None = None,
        model: str | None = None,
        maxCostUsd: float | None = 0.25,
        pipeline: str | None = None,
        **over: Any,
    ) -> list[dict[str, Any]]:
        pdfs = [paper()] if pdfs is None and text is None else pdfs or []
        events: list[dict[str, Any]] = []

        async def emit(event: dict[str, Any]) -> None:
            events.append(event)

        chosen = self.model(provider, baseUrl, model, key)
        asyncio.run(
            draft(
                chosen,
                emit,
                pdfs=pdfs,
                text=text,
                pipeline=pipeline or self.pipeline,
                max_cost_usd=maxCostUsd,
                **over,
            )
        )
        return events


@pytest.fixture
def service(fake):
    return Runner(fake)


@pytest.fixture
def service2(fake):
    return Runner(fake, "2")


def own(address: str, model: str = "m-1", **over: Any) -> dict[str, Any]:
    return {"provider": "own", "baseUrl": f"https://{address}", "model": model, **over}


def of(events: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [e for e in events if e["type"] == kind]
