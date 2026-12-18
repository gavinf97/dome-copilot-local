"""Model providers: the profiles of known hosts, and the caller that sends one question.

Lifted from DOME Registry v3, without the relay and the proxy rules of that service. Any address
that providers.address allows is called directly. A host without a profile gets the generic one,
which steps down what it asks for when the host refuses it.
"""

import asyncio
import json
import math
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any

import httpx

from ..core.cost import estimate_tokens
from ..core.errors import RunError
from . import address

KEY = re.compile(r"[\x21-\x7e]{1,512}")
MODEL_ID = re.compile(r"(?!.*(?://|\.\.))[A-Za-z0-9@](?:[A-Za-z0-9._:/@+-]{0,198}[A-Za-z0-9])?")
ANTHROPIC_VERSION = "2026-10-21"
MAX_RESPONSE = 2 * 1024 * 1024
# A batch of vectors is longer than any answer: 10 vectors of 4,096 numbers are about 1 MB.
MAX_VECTORS_RESPONSE = 16 * 1024 * 1024
# Ten texts a call, the LlamaIndex default that DOME Copilot v1 uses.
EMBED_BATCH = 10
MAX_DIMENSIONS = 16_384
# The longest one call may take: a company's model, and a model on this computer or network.
# A local model may run on a laptop without a graphics card, where one long section can take
# twenty minutes, and it costs nothing to wait for. draft.py chooses between the two.
CALL_SECONDS = 300
LOCAL_CALL_SECONDS = 30 * 60
MAX_TRIES = 3
RETRY_STATUS = frozenset({429, 500, 502, 503, 504, 529})
# A service with a small context window may cut the prompt to fit and say nothing, as Ollama's
# /v1 address does at 4,096 tokens. Its own count of prompt tokens then falls far below what was
# sent. estimate_tokens counts cautiously, and a whole paper comes back at about 0.7 of it, so a
# count below CUT_SHARE of the estimate is a cut. Calls estimated at CUT_LEAST tokens or fewer,
# such as Test connection, are never checked.
CUT_SHARE = 0.55
CUT_LEAST = 2_000
OLLAMA_PORT = 11434


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    adapter: str  # "openai", "anthropic" or "ollama"
    base_url: str
    json_mode: str = "json_schema"  # or "json_object"
    tokens_field: str = "max_tokens"
    body: dict[str, Any] = field(default_factory=dict)
    # Little is known about the service, so what it refuses is left out step by step.
    generic: bool = False
    # The answer comes in parts. AI4EOSC's gateway ends a call that sends nothing for about 50
    # seconds, and its model writes about 20 tokens a second. DOME Copilot v1 streams too.
    stream: bool = False
    # The model that turns text into vectors, so that pipeline 3 finds passages by their meaning.
    embed_model: str | None = None


CUSTOM = Provider("custom", "your model", "openai", "", generic=True)


def provider_for(
    base_url: str = "",
    known: dict[str, Provider] | None = None,
    *,
    provider_id: str | None = None,
) -> Provider:
    """The profile of a typed address, or of a provider in providers.yml chosen by its id.

    Raises address.Refused for an address that is not allowed, or an id that is not in the list.
    With no id, a company with a profile has one address, so a typed path changes nothing there.
    Its own generic profile, and the profile for any other host, keep the address as it was typed.
    `known` is the profiles by host, catalog.load().known_by_host() when not given.
    """
    # Imported here, because the catalogue builds its profiles with this module.
    from .catalog import load

    if provider_id is not None:
        try:
            entry = load().get(provider_id)
        except KeyError:
            raise address.Refused(
                f"No provider has the id {provider_id[:64]!r}, so pick one from the list."
            ) from None
        return entry.provider(base_url)
    found = address.check(base_url)
    known = load().known_by_host() if known is None else known
    provider = known.get(found.host) if found.port is None and found.scheme == "https" else None
    if provider is None:
        return replace(CUSTOM, base_url=found.url)
    if provider.generic and found.path:
        return replace(provider, base_url=provider.base_url + found.path)
    return provider


# What a generic provider is asked for. It starts at the first of each and goes on when refused.
JSON_MODES = ("json_schema", "json_object", "none")
TOKEN_MODES = ("max_tokens", "max_completion_tokens", "half", "none")
MAX_STEPS = 6


@dataclass
class Style:
    """Remembered for the run, so each refusal is paid for once."""

    json: int = 0
    tokens: int = 0
    steps: int = 0

    def next(self, words: str) -> bool:
        """Goes one step on. The words of the fault only choose which step comes first."""
        if self.steps >= MAX_STEPS:
            return False
        about_tokens = "max_tokens" in words or "max_completion_tokens" in words
        about_json = "response_format" in words or "json" in words or "schema" in words
        tokens_first = about_tokens and not about_json
        order = ("tokens", "json") if tokens_first else ("json", "tokens")
        last = {"json": len(JSON_MODES) - 1, "tokens": len(TOKEN_MODES) - 1}
        for name in order:
            if getattr(self, name) < last[name]:
                setattr(self, name, getattr(self, name) + 1)
                self.steps += 1
                return True
        return False


@dataclass(frozen=True)
class Call:
    """One question. `system` and `paper` are the same for every call in a run, for the cache."""

    system: str
    paper: str
    task: str
    schema: dict[str, Any]
    max_tokens: int


@dataclass(frozen=True)
class Completion:
    text: str
    input_miss: int
    input_hit: int
    output: int
    cut_short: bool
    declined: bool


@dataclass(frozen=True)
class Embedded:
    vectors: list[list[float]] = field(repr=False)
    tokens: int


class LostCall(Exception):
    """The request may have been billed and no token count came back."""

    def __init__(self, error: RunError) -> None:
        super().__init__(error.code)
        self.error = error


class CutPrompt(RunError):
    """The service read much less of the prompt than was sent. The call was made and is counted,
    so `completion` holds what it used."""

    def __init__(self, message: str, completion: Completion) -> None:
        super().__init__("too_long", message)
        self.completion = completion


def whole_prompt(call: Call, result: Completion, who: str, advice: str) -> Completion:
    """The result, or CutPrompt when the service reports far fewer prompt tokens than were sent.

    `who` names the one that read the prompt and `advice` says what to do, to end the message.
    """
    sent = estimate_tokens(call.system + call.paper + call.task)
    read = result.input_miss + result.input_hit
    if sent > CUT_LEAST and 0 < read < CUT_SHARE * sent:
        # The estimate counts 3 bytes a token, and most text has about 4.
        shown = max(read + 1, round(sent * 3 / 4, -2))
        raise CutPrompt(
            f"{who} read only {read:,} of about {shown:,.0f} tokens sent, because the context "
            f"window of the model is too small, so {advice}",
            result,
        )
    return result


def _is_ollama(provider: Provider) -> bool:
    if provider.id.startswith("ollama"):
        return True
    try:
        return address.check(provider.base_url).port == OLLAMA_PORT
    except address.Refused:
        return False


def _streamed(stream: bool) -> dict[str, Any]:
    if not stream:
        return {"stream": False}
    return {"stream": True, "stream_options": {"include_usage": True}}


def _generic_body(model: str, call: Call, style: Style, stream: bool = False) -> dict[str, Any]:
    mode, tokens = JSON_MODES[style.json], TOKEN_MODES[style.tokens]
    task = call.task
    if mode != "json_schema":
        task += "\nThe json object must fit this JSON schema:\n"
        task += json.dumps(call.schema, separators=(",", ":"))
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": call.system},
            {"role": "user", "content": f"{call.paper}\n\n{task}"},
        ],
        **_streamed(stream),
    }
    if mode == "json_schema":
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answers", "strict": True, "schema": call.schema},
        }
    elif mode == "json_object":
        body["response_format"] = {"type": "json_object"}
    if tokens == "half":
        body["max_tokens"] = max(1, call.max_tokens // 2)
    elif tokens != "none":
        body[tokens] = call.max_tokens
    return body


def _request(
    provider: Provider, key: str, model: str, call: Call, thinking: bool, style: Style
) -> tuple[str, dict[str, str], dict[str, Any]]:
    bearer = {"Authorization": f"Bearer {key}"} if key else {}
    if provider.generic:
        body = _generic_body(model, call, style, provider.stream)
        return f"{provider.base_url}/chat/completions", bearer, body
    schema = {"type": "json_schema", "schema": call.schema}
    if provider.adapter == "anthropic":
        # Thinking settings and temperature are left out: current models refuse some of them.
        # Refusal fallbacks are left out too, because the entry records which model answered.
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": call.max_tokens,
            "system": call.system,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": call.paper,
                            "cache_control": {"type": "ephemeral"},
                        },
                        {"type": "text", "text": call.task},
                    ],
                }
            ],
            "output_config": {"effort": "medium", "format": schema},
        }
        headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
        return f"{provider.base_url}/messages", headers, body
    task = call.task
    response_format: dict[str, Any] | None
    if provider.json_mode == "none":
        # A service that refuses response_format, such as AI4EOSC's Mistral server, gets the
        # schema in the prompt, as DOME Registry v3 does.
        response_format = None
        task += "\nReply with one json object only. It must fit this JSON schema:\n"
        task += json.dumps(call.schema, separators=(",", ":"))
    elif provider.json_mode == "json_object":
        response_format = {"type": "json_object"}
    else:
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": "answers", "strict": True, "schema": call.schema},
        }
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": call.system},
            {"role": "user", "content": f"{call.paper}\n\n{task}"},
        ],
        **({"response_format": response_format} if response_format else {}),
        **_streamed(provider.stream),
        provider.tokens_field: call.max_tokens,
        **provider.body,
    }
    if provider.id == "deepseek":
        body["thinking"] = {"type": "enabled" if thinking else "disabled"}
        if not thinking:
            body["temperature"] = 0
    return f"{provider.base_url}/chat/completions", bearer, body


def _count(value: Any) -> int:
    good = isinstance(value, int) and not isinstance(value, bool) and value > 0
    return min(value, 10**9) if good else 0  # A hostile service may send any number.


def _parse(provider: Provider, data: Any) -> Completion:
    """Reads a response without trusting its shape."""
    data = data if isinstance(data, dict) else {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    if provider.adapter == "anthropic":
        blocks = data.get("content") if isinstance(data.get("content"), list) else []
        text = "".join(
            b["text"]
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        )
        miss = _count(usage.get("input_tokens")) + _count(usage.get("cache_creation_input_tokens"))
        stop = data.get("stop_reason")
        return Completion(
            text,
            miss,
            _count(usage.get("cache_read_input_tokens")),
            _count(usage.get("output_tokens")),
            stop == "max_tokens",
            stop == "refusal",
        )
    choices = data.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else {}
    choice = choice if isinstance(choice, dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, list):  # Mistral reasoning models return blocks
        content = "".join(
            b["text"]
            for b in content
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        )
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    total = _count(usage.get("prompt_tokens"))
    hit = min(total, _count(usage.get("prompt_cache_hit_tokens")) or _count(cached))
    stop = choice.get("finish_reason")
    return Completion(
        content if isinstance(content, str) else "",
        total - hit,
        hit,
        _count(usage.get("completion_tokens")),
        stop == "length",
        stop in ("content_filter", "refusal") or bool(message.get("refusal")),
    )


def _vectors(data: Any, count: int) -> list[list[float]]:
    """The vectors of one batch, in the order of the texts. ValueError for any other shape."""
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError
    out: list[list[float] | None] = [None] * count
    size = None
    for place, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError
        index = row.get("index", place)
        vector = row.get("embedding")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < count
            or out[index] is not None
            or not isinstance(vector, list)
            or not 0 < len(vector) <= MAX_DIMENSIONS
            or len(vector) != (size or len(vector))
        ):
            raise ValueError
        size = len(vector)
        numbers = [
            float(x) for x in vector if isinstance(x, int | float) and not isinstance(x, bool)
        ]
        if len(numbers) != size or not all(math.isfinite(x) for x in numbers):
            raise ValueError
        out[index] = numbers
    return [v for v in out if v is not None]


def _fault(status: int, body: bytes) -> RunError:
    """Maps a status to a contract code. The provider's words are read here and never passed on."""
    words = body[:20_000].decode("utf-8", "replace").lower()
    if status in (400, 401, 403) and (
        status != 400 or "api key" in words or "api_key" in words or "api-key" in words
    ):
        return RunError(
            "key_refused",
            "The provider did not accept your key, so check the key and that it may use "
            "this model.",
        )
    if status in (402, 429):
        return RunError(
            "quota",
            "The provider has no capacity or credit left for this key, so wait or check the "
            "account with the provider.",
        )
    if status == 413 or (status in (400, 422) and ("context" in words or "too long" in words)):
        return RunError("too_long", "The paper is too long for this model, please choose another.")
    if status == 404:
        return RunError(
            "internal", "The provider does not offer this model to this key, please choose another."
        )
    if status < 400 or status >= 500:
        return RunError("provider_down", "The provider is not answering, please try again later.")
    return RunError(
        "internal", "The provider did not accept the request, please try another model."
    )


def _timeout(seconds: float) -> httpx.Timeout:
    return httpx.Timeout(seconds, connect=15, write=60, pool=30)


class _Client(httpx.AsyncClient):
    """Uses the proxy of the environment, but never for this computer or a private network.

    A proxy set for the internet would otherwise get http://localhost too, and with it the paper,
    or it would refuse it. NO_PROXY cannot name every private network, so the host decides here.
    This overrides a private method of httpx, and tests/test_providers.py checks that it holds.
    """

    def _transport_for_url(self, url: httpx.URL) -> httpx.AsyncBaseTransport:
        if address.is_local(url.host):
            return self._transport
        return super()._transport_for_url(url)


def new_http_client(call_seconds: float | None = None) -> httpx.AsyncClient:
    # trust_env stays on, so a proxy that the person has set in HTTPS_PROXY and NO_PROXY is used
    # for a model on the internet. Redirects are not followed, because a redirect could take the
    # key to another host.
    return _Client(
        follow_redirects=False,
        trust_env=True,
        timeout=_timeout(call_seconds or CALL_SECONDS),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=0),
        headers={"User-Agent": "dome-copilot-local", "Accept-Encoding": "identity"},
    )


class Caller:
    """Calls one provider with one key for one run."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        provider: Provider,
        key: str,
        model: str,
        *,
        thinking: bool = False,
        call_seconds: float | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """`call_seconds` is the longest one call may take, CALL_SECONDS when not given."""
        if not MODEL_ID.fullmatch(model):
            raise RunError("internal", "This model name is not valid.")
        if provider.embed_model is not None and not MODEL_ID.fullmatch(provider.embed_model):
            raise RunError("internal", "This model name is not valid.")
        if key and not KEY.fullmatch(key):
            raise RunError("internal", "This key has characters that a key cannot have.")
        address.check(provider.base_url)
        self._http = http
        self._provider = provider
        self._key = key
        self._thinking = thinking
        self._style = Style()
        self._sleep = sleep
        self._call_seconds = call_seconds
        self.model = model
        self.embed_model = provider.embed_model

    async def ask(self, call: Call) -> Completion:
        data = await self._post(
            lambda style: _request(
                self._provider, self._key, self.model, call, self._thinking, style
            )
        )
        try:
            result = _parse(self._provider, json.loads(data))
        except (ValueError, RecursionError):
            raise LostCall(_down()) from None
        return whole_prompt(call, result, "The model", self._advice())

    async def embed(self, texts: list[str]) -> Embedded:
        """The vectors of the texts from the embedding model of the provider, in batches.

        Only a provider whose profile names an embedding model has one. Pipeline 3 finds passages
        by their words alone without it.
        """
        if self.embed_model is None or self._provider.adapter != "openai":
            raise RunError("internal", "This model cannot find passages in a paper.")
        url = f"{self._provider.base_url}/embeddings"
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        vectors: list[list[float]] = []
        tokens = 0
        for at in range(0, len(texts), EMBED_BATCH):
            batch = texts[at : at + EMBED_BATCH]
            body = {"model": self.embed_model, "input": batch, "encoding_format": "float"}
            data = await self._post(lambda _, b=body: (url, headers, b), MAX_VECTORS_RESPONSE)
            try:
                found = json.loads(data)
                vectors += _vectors(found, len(batch))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise LostCall(_down()) from None
            usage = found.get("usage") if isinstance(found.get("usage"), dict) else {}
            tokens += _count(usage.get("prompt_tokens")) or _count(usage.get("total_tokens"))
        return Embedded(vectors, tokens)

    async def _post(
        self,
        build: Callable[[Style], tuple[str, dict[str, str], dict[str, Any]]],
        most: int = MAX_RESPONSE,
    ) -> bytes:
        """The body of a 200 answer. Tries again when it may, and maps faults to contract codes."""
        down = _down()
        attempt = 1
        while True:
            wait = min(20.0, 1.5 * 2**attempt) * random.uniform(0.5, 1.0)  # noqa: S311
            style = replace(self._style)
            url, headers, body = build(style)
            try:
                status, retry_after, data = await self._send(url, headers, body, most)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError, httpx.PoolTimeout):
                # Nothing reached the provider, so nothing was billed.
                if attempt == MAX_TRIES:
                    raise down from None
                attempt += 1
                await self._sleep(wait)
                continue
            except (httpx.HTTPError, TimeoutError, _TooBig):
                raise LostCall(down) from None
            if status == 200:
                return data
            if status in RETRY_STATUS and attempt < MAX_TRIES:
                attempt += 1
                await self._sleep(max(wait, retry_after))
                continue
            fault = _fault(status, data)
            if status in (400, 422) and fault.code == "internal" and self._step(style, data):
                continue
            raise fault

    def _advice(self) -> str:
        if _is_ollama(self._provider):
            return "choose the ollama provider, which sets num_ctx for each paper."
        return "choose a model with a larger context."

    def _step(self, used: Style, data: bytes) -> bool:
        """Asks for less. True when the same question may be asked again in another way."""
        if not self._provider.generic:
            return False
        if used != self._style:
            return True  # Another call of this run has gone on already.
        return self._style.next(data[:20_000].decode("utf-8", "replace").lower())

    async def _send(
        self, url: str, headers: dict[str, str], body: dict[str, Any], most: int = MAX_RESPONSE
    ) -> tuple[int, float, bytes]:
        # Set for each call too, as a shared client may have been made with a shorter wait.
        seconds = self._call_seconds or CALL_SECONDS
        async with (
            asyncio.timeout(seconds),
            self._http.stream(
                "POST", url, headers=headers, json=body, timeout=_timeout(seconds)
            ) as response,
        ):
            events = "text/event-stream" in response.headers.get("content-type", "")
            if body.get("stream") is True and response.status_code == 200 and events:
                return 200, 0.0, await _joined(response, most)
            data = bytearray()
            async for chunk in response.aiter_bytes(65_536):
                data += chunk
                if len(data) > most:
                    raise _TooBig
            value, status = response.headers.get("retry-after", ""), response.status_code
            retry_after = min(20.0, float(value)) if value.isascii() and value.isdecimal() else 0.0
            return status, retry_after, bytes(data)


async def _joined(response: httpx.Response, most: int) -> bytes:
    """A streamed answer, put together as the one JSON answer of a call that is not streamed.

    Each part is a `data:` line of server-sent events. A stream that ends without `[DONE]` or a
    reason to stop was cut, and counts as lost.
    """
    parts: list[str] = []
    size = 0
    finish: str | None = None
    usage: dict[str, Any] | None = None
    refusal = False
    done = False
    async for line in response.aiter_lines():
        if len(line) > most:
            raise _TooBig
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            break
        try:
            event = json.loads(data)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        choices = event.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict):
            continue
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        text = delta.get("content")
        if isinstance(text, str) and text:
            parts.append(text)
            size += len(text)
            if size > most:
                raise _TooBig
        refusal = refusal or bool(delta.get("refusal"))
        if isinstance(choice.get("finish_reason"), str):
            finish = choice["finish_reason"]
    if not done and finish is None:
        raise httpx.ReadError("stream cut")
    message: dict[str, Any] = {"role": "assistant", "content": "".join(parts)}
    if refusal:
        message["refusal"] = True
    whole = {"choices": [{"message": message, "finish_reason": finish}], "usage": usage or {}}
    return json.dumps(whole).encode()


def _down() -> RunError:
    return RunError("provider_down", "The provider is not answering, please try again later.")


class _TooBig(Exception):
    pass
