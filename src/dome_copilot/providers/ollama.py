"""The native Ollama API, /api/chat, for models on the person's own computer.

The OpenAI-style /v1 address of Ollama cannot set the context size, and Ollama starts most models
at 4k tokens on a computer with less than 24 GiB of graphics memory, so a paper would not fit.
Here each call sets options.num_ctx from the size of the paper, within the limit of the model that
/api/show gives, and asks for the JSON schema through `format`. Checked against
https://docs.ollama.com/api/chat on 2 December 2026.

`OllamaCaller` has the same `ask(call)` and `model` as providers.caller.Caller, so a run can use
either. The pure parts (`request`, `parse`, `fault`) can also be called from Caller itself.
"""

import asyncio
import json
import random
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import httpx

from ..core.cost import estimate_tokens
from ..core.errors import RunError
from . import address
from .caller import (
    JSON_MODES,
    KEY,
    MAX_RESPONSE,
    MAX_TRIES,
    MODEL_ID,
    Call,
    Completion,
    LostCall,
    Provider,
    Style,
    _count,
)
from .caller import _fault as _common_fault
from .models import CONNECT_ERRORS, TooBig, send

DEFAULT_URL = "http://localhost:11434"
# A local model on a processor alone may take many minutes for one answer.
OLLAMA_SECONDS = 1800.0
SHOW_SECONDS = 20.0
MIN_CONTEXT = 4096
CONTEXT_STEP = 1024
LEAST_OUTPUT = 1500
# The chat template adds a few tokens around each message.
TEMPLATE_TOKENS = 64
RETRY_STATUS = frozenset({429, 502, 503, 504})
MEMORY_WORDS = ("memory", "unable to allocate", "cudamalloc", "insufficient", "oom")


def not_running(base_url: str) -> RunError:
    return RunError(
        "provider_down",
        f"Ollama is not answering at {base_url}, so start the Ollama app or run ollama serve.",
    )


def _cut_off() -> RunError:
    return RunError(
        "provider_down",
        "Ollama stopped before the answer was complete, so try again or choose a smaller model.",
    )


def _words(body: bytes) -> str:
    return body[:20_000].decode("utf-8", "replace").lower()


def fault(status: int, body: bytes, base_url: str = DEFAULT_URL) -> RunError:
    """Maps an Ollama fault to a contract code. Ollama's own words are read here, never shown."""
    words = _words(body)
    if status == 404 and "not found" in words:
        return RunError(
            "internal", "This model is not in Ollama yet, so pull it with ollama pull first."
        )
    if status >= 400 and any(w in words for w in MEMORY_WORDS):
        return RunError(
            "provider_down",
            "Ollama could not load this model in the free memory, so choose a smaller model "
            "or close other programs.",
        )
    if status in (400, 500) and ("context" in words or "too long" in words):
        return RunError(
            "too_long", "The paper is too long for this model, so choose one with a longer context."
        )
    if status == 400 and "does not support" in words:
        return RunError("internal", "This model cannot answer in this way, so choose another.")
    if status >= 500:
        # Ollama runs on this computer, so waiting for it does not help as it does for a service.
        return RunError(
            "provider_down",
            "Ollama stopped with an error while it was answering, so try again, and if it happens "
            "again, read the Ollama log or choose a smaller model.",
        )
    return _common_fault(status, body)


def context_size(
    call: Call, limit: int | None, cap: int | None = None, *, schema_in_prompt: bool = True
) -> tuple[int, int]:
    """(num_ctx, num_predict) for one call. Raises RunError too_long when the paper cannot fit.

    `limit` is what the model can take, from /api/show. `cap` is a lower limit that the person
    set because of the memory of their computer. The count of tokens is cautious, so num_ctx is
    a little larger than it needs to be.
    """
    text = call.system + call.paper + call.task
    if schema_in_prompt:
        text += json.dumps(call.schema, separators=(",", ":"))
    prompt = estimate_tokens(text) + TEMPLATE_TOKENS
    ceilings = [c for c in (limit, cap) if c]
    ceiling = min(ceilings) if ceilings else None
    if ceiling is not None and prompt + min(LEAST_OUTPUT, call.max_tokens) > ceiling:
        raise RunError(
            "too_long", "The paper is too long for this model, so choose one with a longer context."
        )
    total = prompt + call.max_tokens
    size = max(MIN_CONTEXT, -(-total // CONTEXT_STEP) * CONTEXT_STEP)
    if ceiling is not None:
        size = min(size, ceiling)
    return size, max(1, min(call.max_tokens, size - prompt))


def request(
    provider: Provider,
    key: str,
    model: str,
    call: Call,
    thinking: bool | None,
    style: Style,
    limit: int | None = None,
    cap: int | None = None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The url, headers and body of one /api/chat call.

    `thinking` None leaves the field out, for a model that refuses both values.
    """
    mode = JSON_MODES[style.json]
    # Ollama's documents advise giving the schema in the prompt as well as in `format`.
    task = f"{call.task}\nThe json object must fit this JSON schema:\n"
    task += json.dumps(call.schema, separators=(",", ":"))
    num_ctx, num_predict = context_size(call, limit, cap)
    extra = dict(provider.body)
    options = {**(extra.pop("options", None) or {}), "num_ctx": num_ctx, "num_predict": num_predict}
    body: dict[str, Any] = {
        **extra,
        "model": model,
        "messages": [
            {"role": "system", "content": call.system},
            {"role": "user", "content": f"{call.paper}\n\n{task}"},
        ],
        "stream": False,
        "options": options,
        # Without these, Ollama drops the start of a long prompt and says nothing.
        "truncate": False,
        "shift": False,
    }
    if thinking is not None:
        body["think"] = thinking
    if mode == "json_schema":
        body["format"] = call.schema
    elif mode == "json_object":
        body["format"] = "json"
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return f"{provider.base_url}/api/chat", headers, body


def parse(data: Any) -> Completion:
    """Reads an /api/chat answer without trusting its shape."""
    data = data if isinstance(data, dict) else {}
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    content = message.get("content")
    # Ollama reports the prompt tokens it worked through and, apart, those it found in its cache.
    miss = _count(data.get("prompt_eval_count"))
    hit = _count(data.get("prompt_eval_cached_count"))
    return Completion(
        content if isinstance(content, str) else "",
        miss,
        hit,
        _count(data.get("eval_count")),
        data.get("done_reason") == "length" or data.get("done") is False,
        False,
    )


def _context_from_show(data: Any) -> int | None:
    info = data.get("model_info") if isinstance(data, dict) else None
    if not isinstance(info, dict):
        return None
    arch = info.get("general.architecture")
    keys = [f"{arch}.context_length"] if isinstance(arch, str) else []
    keys += sorted(k for k in info if isinstance(k, str) and k.endswith(".context_length"))
    for name in keys:
        value = info.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return min(value, 10_000_000)
    return None


async def context_limit(
    http: httpx.AsyncClient, base_url: str, model: str, key: str = "", seconds: float = SHOW_SECONDS
) -> int | None:
    """The longest context the model can take, from POST /api/show. None when it is not given.

    Raises RunError when Ollama is not running or does not have the model.
    """
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        status, data = await send(
            http,
            "POST",
            f"{base_url}/api/show",
            headers,
            {"model": model},
            seconds=seconds,
            limit=MAX_RESPONSE * 8,
        )
    except CONNECT_ERRORS:
        raise not_running(base_url) from None
    except (httpx.HTTPError, TimeoutError, TooBig):
        return None
    if status != 200:
        if status == 404:
            raise fault(404, b"not found", base_url)
        return None
    try:
        return _context_from_show(json.loads(data))
    except (ValueError, RecursionError):
        return None


class OllamaCaller:
    """Calls one Ollama model for one run, with the same ask() as providers.caller.Caller."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        provider: Provider,
        key: str,
        model: str,
        *,
        thinking: bool = False,
        cap: int | None = None,
        seconds: float = OLLAMA_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not MODEL_ID.fullmatch(model):
            raise RunError("internal", "This model name is not valid.")
        if key and not KEY.fullmatch(key):
            raise RunError("internal", "This key has characters that a key cannot have.")
        address.check(provider.base_url)
        self._http = http
        self._provider = provider
        self._key = key
        self._thinking: bool | None = thinking
        self._cap = cap
        self._seconds = seconds
        self._sleep = sleep
        # The first call asks for the schema, or for plain JSON when the profile says json_object,
        # and each later call asks in the way that worked.
        self._style = Style()
        if not provider.generic and provider.json_mode == "json_object":
            self._style.json = 1
        self._limit: int | None = None
        self._looked = False
        self._lock = asyncio.Lock()
        self.model = model

    async def limit(self) -> int | None:
        """The model's context limit, asked for once a run."""
        async with self._lock:
            if not self._looked:
                self._limit = await context_limit(
                    self._http, self._provider.base_url, self.model, self._key
                )
                self._looked = True
        return self._limit

    async def ask(self, call: Call) -> Completion:
        base = self._provider.base_url
        limit = await self.limit()
        attempt = 1
        while True:
            wait = min(20.0, 1.5 * 2**attempt) * random.uniform(0.5, 1.0)  # noqa: S311
            style = replace(self._style)
            thinking = self._thinking
            url, headers, body = request(
                self._provider, self._key, self.model, call, thinking, style, limit, self._cap
            )
            try:
                status, data = await send(
                    self._http,
                    "POST",
                    url,
                    headers,
                    body,
                    seconds=self._seconds,
                    limit=MAX_RESPONSE,
                )
            except CONNECT_ERRORS:
                if attempt == MAX_TRIES:
                    raise not_running(base) from None
                attempt += 1
                await self._sleep(wait)
                continue
            except (httpx.HTTPError, TimeoutError, TooBig):
                raise LostCall(_cut_off()) from None
            if status == 200:
                try:
                    result = parse(json.loads(data))
                except (ValueError, RecursionError):
                    raise LostCall(_cut_off()) from None
                # No check of the count read here: num_ctx is set from the size of the paper and a
                # paper that cannot fit is refused before the call, while Ollama may count only
                # the tokens it did not have in its cache, which would stop a whole prompt.
                return result
            error = fault(status, data, base)
            words = _words(data)
            if status in RETRY_STATUS and attempt < MAX_TRIES:
                attempt += 1
                await self._sleep(wait)
                continue
            if status == 400 and "think" in words and thinking is not None:
                if self._thinking == thinking:
                    self._thinking = False if thinking else None
                continue
            memory = any(w in words for w in MEMORY_WORDS)
            steppable = error.code in ("internal", "provider_down") and not memory
            if status in (400, 500) and steppable and self._step(style, words):
                continue
            raise error

    def _step(self, used: Style, words: str) -> bool:
        """Asks for plain JSON, then for none, when Ollama cannot use the schema."""
        if used != self._style:
            return True  # Another call of this run has gone on already.
        if not any(w in words for w in ("format", "schema", "grammar", "json")):
            return False
        if self._style.json >= len(JSON_MODES) - 1:
            return False
        self._style.json += 1
        return True
