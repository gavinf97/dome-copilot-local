"""Test connection: one short request that shows whether a model can be used, and how.

It finds out whether the address answers, whether the key is accepted, which way of asking for
JSON works (a JSON schema, then plain JSON, then nothing), and the context length where the
service says it. `fits()` then says which mode suits a paper of a given size.

On a paid service the test costs a few hundred tokens.
"""

import json
from dataclasses import dataclass, replace

import httpx

from ..core.errors import RunError
from . import ollama
from .caller import (
    JSON_MODES,
    MAX_RESPONSE,
    TOKEN_MODES,
    Call,
    Completion,
    Provider,
    Style,
    _fault,
    _parse,
    _request,
)
from .models import CONNECT_ERRORS, TooBig, list_models, send

PROBE_SECONDS = 60.0
# A local model may have to load from disk first.
LOCAL_PROBE_SECONDS = 300.0
TEST_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
TEST_CALL = Call(
    "You check that a connection works. Reply with json only.",
    "This is a test.",
    'Reply with the json object {"ok": true}.',
    TEST_SCHEMA,
    512,
)
MODE_WORDS = {
    "json_schema": "with a JSON schema",
    "json_object": "in plain JSON without a schema",
    "none": "without a JSON setting, so drafts may fail more often",
}


@dataclass(frozen=True)
class ProbeResult:
    reachable: bool
    # None when no key was sent and none was asked for.
    key_accepted: bool | None
    # The first of json_schema, json_object and none that worked. None when nothing worked.
    json_mode: str | None
    context_tokens: int | None
    message: str

    @property
    def ok(self) -> bool:
        return self.reachable and self.key_accepted is not False and self.json_mode is not None


def tuned(provider: Provider, result: ProbeResult) -> Provider:
    """The profile to use for a run, asking straight away in the way that worked."""
    if result.json_mode in ("json_schema", "json_object") and not provider.generic:
        return replace(provider, json_mode=result.json_mode)
    if result.json_mode == "none" and provider.json_mode != "none":
        return replace(provider, generic=True)
    return provider


def _modes(provider: Provider) -> tuple[str, ...]:
    if provider.adapter == "anthropic":
        return ("json_schema",)
    first = "json_schema" if provider.generic else provider.json_mode
    return JSON_MODES[JSON_MODES.index(first) :]


def _build(provider: Provider, key: str, model: str, mode: str):
    # The test reads one whole answer, so it is never streamed.
    provider = replace(provider, stream=False)
    style = Style(json=JSON_MODES.index(mode))
    if provider.adapter == "ollama":
        return ollama.request(provider, key, model, TEST_CALL, False, style)
    if provider.adapter == "anthropic" or (mode != "none" and not provider.generic):
        return _request(replace(provider, json_mode=mode), key, model, TEST_CALL, False, style)
    if provider.tokens_field in TOKEN_MODES:
        style.tokens = TOKEN_MODES.index(provider.tokens_field)
    return _request(replace(provider, generic=True), key, model, TEST_CALL, False, style)


def _read(provider: Provider, data: bytes) -> Completion:
    value = json.loads(data)
    return ollama.parse(value) if provider.adapter == "ollama" else _parse(provider, value)


def _is_json(text: str) -> bool:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


def _fault_for(provider: Provider, status: int, data: bytes) -> RunError:
    if provider.adapter == "ollama":
        return ollama.fault(status, data, provider.base_url)
    return _fault(status, data)


async def context_tokens(
    http: httpx.AsyncClient,
    provider: Provider,
    key: str,
    model: str,
    list_kind: str = "openai",
    local: bool = False,
) -> int | None:
    """The most context the model takes, where the service says it. None when it does not."""
    try:
        if provider.adapter == "ollama":
            return await ollama.context_limit(http, provider.base_url, model, key)
        if list_kind == "none":
            return None
        found = await list_models(
            http, list_kind, provider.base_url, key, adapter=provider.adapter, local=local
        )
    except RunError:
        return None
    info = found.find(model)
    return info.context_tokens if info else None


def _result(
    reachable: bool, key: bool | None, mode: str | None, message: str, context: int | None = None
) -> ProbeResult:
    return ProbeResult(reachable, key, mode, context, message)


async def probe(
    http: httpx.AsyncClient,
    provider: Provider,
    key: str,
    model: str,
    *,
    list_kind: str = "openai",
    local: bool = False,
    seconds: float | None = None,
) -> ProbeResult:
    """Sends the test question, stepping down the JSON setting until one is accepted."""
    seconds = seconds or (LOCAL_PROBE_SECONDS if local else PROBE_SECONDS)
    sent_key = bool(key)
    where = provider.base_url
    for mode in _modes(provider):
        try:
            url, headers, body = _build(provider, key, model, mode)
            status, data = await send(
                http, "POST", url, headers, body, seconds=seconds, limit=MAX_RESPONSE
            )
        except RunError as error:
            return _result(True, None, None, error.message)
        except CONNECT_ERRORS:
            if provider.adapter == "ollama":
                return _result(False, None, None, ollama.not_running(where).message)
            words = (
                f"Nothing is answering at {where}, so check that the server is running."
                if local
                else "The address could not be reached, so check it and your connection."
            )
            return _result(False, None, None, words)
        except (httpx.TimeoutException, TimeoutError):
            return _result(
                True,
                None,
                None,
                f"The model did not answer within {seconds:g} seconds, so try again or choose "
                "a smaller model.",
            )
        except (httpx.HTTPError, TooBig):
            return _result(True, None, None, "The answer could not be read, so try another model.")
        if status == 200:
            try:
                completion = _read(provider, data)
            except (ValueError, RecursionError):
                continue
            accepted = True if sent_key else None
            if completion.declined:
                return _result(True, accepted, None, "The model declined the test, so try another.")
            usable = _is_json(completion.text) or (completion.cut_short and mode != "none")
            if usable or (mode == "none" and completion.text.strip()):
                context = await context_tokens(http, provider, key, model, list_kind, local)
                words = f"Connected. The model answered {MODE_WORDS[mode]}."
                return _result(True, accepted, mode, words, context)
            continue  # The service ignored the setting, so ask in the next way.
        error = _fault_for(provider, status, data)
        if error.code == "key_refused":
            return _result(True, False, None, error.message)
        if error.code == "quota":
            return _result(True, True if sent_key else None, None, error.message)
        if status in (400, 422) and error.code == "internal":
            continue
        if status == 500 and provider.adapter == "ollama" and error.code == "internal":
            continue
        return _result(True, None, None, error.message)
    return _result(
        True,
        True if sent_key else None,
        None,
        "The model did not give JSON in any of the ways Copilot asks, so choose another model.",
    )


# Sizes of the prompts, measured on 2 December 2026 from the prompts lifted from DOME Registry v3:
# the system text is about 3,400 characters, the large model task 19,900 and its schema 6,200, and
# the longest section task of the small model mode is 7,100 with a schema of 2,500.
WHOLE_PROMPT_CHARS = 30_000
SECTION_PROMPT_CHARS = 13_000
# The least room for an answer that core/mode_large.py and core/run.py accept.
WHOLE_OUTPUT = 6_000
SECTION_OUTPUT = 4_000
# The short context mode reads passages, so its calls do not grow with the paper. These are
# INPUT_CHARS and LEAST_FIELD of core/mode_short_context.py, and a test keeps them the same.
PASSAGES_PROMPT_CHARS = 28_000
PASSAGES_OUTPUT = 600


def _tokens(chars: int) -> int:
    """The cautious count of core/cost.py: 3 characters a token."""
    return chars // 3 + 50


@dataclass(frozen=True)
class Fit:
    # The mode that suits, "large", "small" or "short-context", or "too_small", or "unknown" when
    # the length is not known.
    choice: str
    needed_whole: int
    needed_sections: int
    message: str


def fits(paper_chars: int, context_tokens: int | None) -> Fit:
    """Which mode suits a paper of this many characters in a model with this context.

    The large model mode drafts every answer in one call and needs room for one long answer. The
    small model mode asks one section at a time, so each answer is shorter, but every call still
    holds the whole paper. The short context mode reads the paper in passages, so that a paper
    longer than the model takes still fits.
    """
    paper_chars = max(0, paper_chars)
    whole = _tokens(paper_chars + WHOLE_PROMPT_CHARS) + WHOLE_OUTPUT
    sections = _tokens(paper_chars + SECTION_PROMPT_CHARS) + SECTION_OUTPUT
    if context_tokens is None:
        words = (
            "The context length of this model is not known, so Copilot drafts all answers in "
            "one pass and stops if the paper does not fit."
        )
        return Fit("unknown", whole, sections, words)
    if context_tokens >= whole:
        words = "The paper fits, so Copilot drafts all answers in one pass."
        return Fit("large", whole, sections, words)
    if context_tokens >= sections:
        words = (
            "The paper fits but leaves little room for answers, so Copilot drafts one section "
            "at a time."
        )
        return Fit("small", whole, sections, words)
    if context_tokens >= _tokens(PASSAGES_PROMPT_CHARS) + PASSAGES_OUTPUT:
        words = (
            "The paper is longer than this model takes at once, so Copilot drafts each answer "
            "from the passages of the paper closest to its question."
        )
        return Fit("short-context", whole, sections, words)
    words = (
        f"This paper needs about {sections:,} tokens and the model takes {context_tokens:,}, so "
        "choose a model with a longer context."
    )
    return Fit("too_small", whole, sections, words)
