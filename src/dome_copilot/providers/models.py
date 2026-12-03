"""Asks a service which models it has, so the person can choose one from a list.

OpenAI-style services answer GET {base}/models, and Ollama answers GET /api/tags. A list is a
help only: a service that has none, or refuses, still works when the person types a model name.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx

from ..core.errors import RunError
from .caller import ANTHROPIC_VERSION, MODEL_ID

LIST_SECONDS = 15.0
MAX_LIST = 16 * 1024 * 1024  # OpenRouter and Hugging Face send long lists with prices.
MAX_MODELS = 5_000
# Where services put the context length in a model list. Checked on 2 December 2026.
CONTEXT_FIELDS = (
    "context_length",  # OpenRouter, Hugging Face router
    "context_window",  # DeepSeek, Groq
    "max_model_len",  # vLLM
    "max_input_tokens",  # Anthropic
    "max_context_length",  # Mistral, LM Studio
    "inputTokenLimit",  # Google
)
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError, httpx.PoolTimeout)


@dataclass(frozen=True)
class ModelInfo:
    id: str
    context_tokens: int | None = None


@dataclass(frozen=True)
class ModelList:
    models: tuple[ModelInfo, ...]
    # Names that a model call cannot use, such as a file path from llama.cpp without --alias.
    skipped: int = 0

    def find(self, model: str) -> ModelInfo | None:
        return next((m for m in self.models if m.id == model), None)


class TooBig(Exception):
    pass


async def send(
    http: httpx.AsyncClient,
    method: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
    *,
    seconds: float,
    limit: int,
) -> tuple[int, bytes]:
    """One request, read up to `limit` bytes. Raises httpx errors, TimeoutError or TooBig."""
    timeout = httpx.Timeout(seconds, connect=min(seconds, 10.0))
    async with (
        asyncio.timeout(seconds),
        http.stream(method, url, headers=headers, json=body, timeout=timeout) as response,
    ):
        data = bytearray()
        async for chunk in response.aiter_bytes(65_536):
            data += chunk
            if len(data) > limit:
                raise TooBig
        return response.status_code, bytes(data)


def headers_for(adapter: str, key: str) -> dict[str, str]:
    """How each kind of service takes a key. The key goes in a header and nowhere else."""
    if adapter == "anthropic":
        return {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    return {"Authorization": f"Bearer {key}"} if key else {}


def context_of(item: dict[str, Any]) -> int | None:
    values = [item.get(name) for name in CONTEXT_FIELDS]
    meta = item.get("meta")
    if isinstance(meta, dict):
        values.append(meta.get("n_ctx_train"))  # llama.cpp
    top = item.get("top_provider")
    if isinstance(top, dict):
        values.append(top.get("context_length"))  # OpenRouter
    for value in values:
        if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= 100_000_000:
            return value
    return None


def _read(kind: str, data: Any) -> ModelList:
    if kind == "ollama":
        items = data.get("models") if isinstance(data, dict) else None
    else:
        items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("no list")
    found: dict[str, ModelInfo] = {}
    skipped = 0
    for item in items[:MAX_MODELS]:
        if not isinstance(item, dict):
            continue
        name = (item.get("name") or item.get("model")) if kind == "ollama" else item.get("id")
        if not isinstance(name, str):
            continue
        if not MODEL_ID.fullmatch(name):
            skipped += 1
            continue
        found.setdefault(name, ModelInfo(name, None if kind == "ollama" else context_of(item)))
    return ModelList(tuple(sorted(found.values(), key=lambda m: m.id.lower())), skipped)


def _fault(status: int, local: bool) -> RunError:
    if status in (401, 403):
        return RunError("key_refused", "The service did not accept the key, so check it.")
    if status in (404, 405):
        return RunError(
            "internal", "This address does not list its models, so type the model name instead."
        )
    if status == 429:
        return RunError("quota", "The service is busy, so wait a moment or type the model name.")
    where = "the server on your computer" if local else "the service"
    return RunError(
        "provider_down", f"{where.capitalize()} could not list its models, so type the model name."
    )


async def list_models(
    http: httpx.AsyncClient,
    kind: str,
    base_url: str,
    key: str = "",
    *,
    adapter: str = "openai",
    local: bool = False,
    seconds: float = LIST_SECONDS,
) -> ModelList:
    """The models of one service. `kind` is the list_models field of providers.yml.

    Raises RunError with a sentence to show. The key is sent only in a header.
    """
    if kind == "none":
        raise RunError("internal", "This service does not list its models, so type the model name.")
    if kind == "ollama":
        url, headers = f"{base_url}/api/tags", headers_for("openai", key)
    else:
        # Anthropic sends 20 at a time unless asked for more.
        query = "?limit=1000" if adapter == "anthropic" else ""
        url, headers = f"{base_url}/models{query}", headers_for(adapter, key)
    try:
        status, data = await send(http, "GET", url, headers, seconds=seconds, limit=MAX_LIST)
    except CONNECT_ERRORS:
        if local:
            words = f"Nothing is answering at {base_url}, so check that the server is running."
        else:
            words = "The service is not answering, so check the address and your connection."
        raise RunError("provider_down", words) from None
    except (httpx.TimeoutException, TimeoutError):
        raise RunError(
            "provider_down",
            f"The service did not send its models within {seconds:g} seconds, so type the name.",
        ) from None
    except (httpx.HTTPError, TooBig):
        raise RunError(
            "provider_down", "The model list could not be read, so type the model name instead."
        ) from None
    if status != 200:
        raise _fault(status, local)
    try:
        return _read(kind, json.loads(data))
    except (ValueError, RecursionError):
        raise RunError(
            "internal", "The service sent a model list that could not be read, so type the name."
        ) from None
