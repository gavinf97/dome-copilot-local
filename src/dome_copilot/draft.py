"""Draft DOME answers from a paper. The one entry point for the server, the command line and tests.

    found = model("http://localhost:11434/v1", "qwen3:8b")
    found = model("", "gemma4", provider="ollama")  # a provider in providers.yml, by its id
    await draft(found, emit, pdfs=[paper_bytes])

`emit` receives each event as a dict, in the shape of contracts/copilot-events.md in DOME
Registry v3. A fault in the run is an `error` event. Only a bad request raises, before anything
is read or sent.
"""

import asyncio
import math
import os
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .core import modes
from .core import run as core_run
from .core.cost import Ledger, now_utc, rate_for
from .core.details import schema as details_schema
from .core.errors import RunError
from .core.mode_short_context import make
from .core.pdf import MAX_CHARACTERS, has_magic, read_paper
from .core.run import Job
from .providers import Caller, Provider, Refused, address, caller, new_http_client, provider_for
from .providers.ollama import OllamaCaller
from .providers.probe import context_tokens, fits

Emit = Callable[[dict[str, Any]], Awaitable[None]]

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
MAX_TEXT = 4 * 1024 * 1024
MAX_TITLE = 1000
# The modes, by id. The pipeline numbers they had before, 1, 2 and 3, are still accepted.
MODES = modes.IDS
TASKS = ("answers", "details")
DEFAULT_MODE = modes.LARGE.id
RUN_SECONDS_ENV = "DOME_COPILOT_RUN_SECONDS"
CALL_SECONDS_ENV = "DOME_COPILOT_CALL_SECONDS"
MAX_SECONDS = 7 * 24 * 60 * 60
# The context limit a person may set for Ollama, in tokens.
MIN_CAP = 4096
MAX_CAP = 10_000_000


class BadRequest(ValueError):
    """The request cannot start a run. The message is a sentence to show as it is."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Model:
    """Which model answers, at which address, with which key. An empty key sends none."""

    provider: Provider
    name: str
    key: str = field(default="", repr=False)
    thinking: bool = False
    # The longest a run and one call may take. None takes the default for the address.
    run_seconds: float | None = None
    call_seconds: float | None = None
    # The most context, in tokens, that Ollama may use, set because of the memory of the computer.
    cap: int | None = None


def model(
    base_url: str,
    name: str,
    key: str = "",
    *,
    thinking: bool = False,
    run_seconds: float | None = None,
    call_seconds: float | None = None,
    provider: str | None = None,
    cap: int | None = None,
) -> Model:
    """A model at a typed address, with the profile of its host when the host is a known one.

    `provider` is the id of an entry in providers.yml, whose profile is then used, with the typed
    address where the entry allows one. Without one, a local address at Ollama's port 11434 gets
    the native Ollama entry, even when typed with /v1. `cap` is the context limit for Ollama.
    """
    if provider is None and _ollama_port(base_url):
        # Ollama's /v1 address cannot set the context size, so its own API is used.
        provider = "ollama"
    try:
        found = provider_for(base_url, provider_id=provider)
    except Refused as refused:
        raise BadRequest(refused.message) from None
    _seconds(run_seconds, "The run time limit")
    _seconds(call_seconds, "The call time limit")
    if cap is not None and (
        isinstance(cap, bool) or not isinstance(cap, int) or not MIN_CAP <= cap <= MAX_CAP
    ):
        raise BadRequest(f"The context limit must be a whole number of tokens from {MIN_CAP:,}.")
    return Model(found, name, key, thinking, run_seconds, call_seconds, cap)


def _ollama_port(base_url: str) -> bool:
    """True for an address on this computer or network at the port that Ollama listens on."""
    try:
        found = address.check(base_url)
    except Refused:
        return False
    return found.local and found.port == caller.OLLAMA_PORT


def _seconds(value: Any, what: str) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not 0 < value <= MAX_SECONDS
    ):
        raise BadRequest(f"{what} must be a number of seconds above 0 and up to 7 days.")
    return float(value)


def _from_environment(name: str, environ: Mapping[str, str]) -> float | None:
    text = environ.get(name, "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    return _seconds(value, name)


def time_limits(
    chosen: Model,
    run_seconds: float | None = None,
    call_seconds: float | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[float, float]:
    """The longest a run and one call may take, in seconds.

    An argument of draft() comes first, then the model's own, then DOME_COPILOT_RUN_SECONDS and
    DOME_COPILOT_CALL_SECONDS, then the default. A model on this computer or a private network
    gets 3 hours a run and 30 minutes a call, because it may run slowly on a laptop and waiting
    costs nothing. A company's model gets 20 minutes and 5, so that a stuck run is not paid for.
    """
    environ = os.environ if environ is None else environ
    local = address.check(chosen.provider.base_url).local
    run = (
        _seconds(run_seconds, "The run time limit")
        or chosen.run_seconds
        or _from_environment(RUN_SECONDS_ENV, environ)
        or (core_run.LOCAL_RUN_SECONDS if local else core_run.RUN_SECONDS)
    )
    call = (
        _seconds(call_seconds, "The call time limit")
        or chosen.call_seconds
        or _from_environment(CALL_SECONDS_ENV, environ)
        or (caller.LOCAL_CALL_SECONDS if local else caller.CALL_SECONDS)
    )
    return run, call


def _caller(client: httpx.AsyncClient, chosen: Model, call_limit: float) -> Any:
    """The native Ollama caller for the ollama adapter, which sets the context for each paper."""
    if chosen.provider.adapter == "ollama":
        return OllamaCaller(
            client,
            chosen.provider,
            chosen.key,
            chosen.name,
            thinking=chosen.thinking,
            cap=chosen.cap,
            seconds=call_limit,
        )
    return Caller(
        client,
        chosen.provider,
        chosen.key,
        chosen.name,
        thinking=chosen.thinking,
        call_seconds=call_limit,
    )


def mode_of(mode: str) -> str:
    """The id of a mode named by its id or its old pipeline number."""
    found = modes.of(mode) if isinstance(mode, str) else None
    if found is None:
        raise BadRequest("The mode must be large, small or short-context.")
    return found.id


def version(mode: str = DEFAULT_MODE, task: str = "answers") -> str:
    """The mode and prompt version that a run reports in `started`, such as large@1.0.0."""
    return modes.prompt_version(modes.DETAILS if task == "details" else mode_of(mode))


def _check(
    pdfs: Sequence[bytes],
    text: str | None,
    title: str | None,
    mode: str,
    task: str,
    publication: Any,
    max_cost_usd: Any,
) -> None:
    mode_of(mode)
    if task not in TASKS:
        raise BadRequest("The task must be answers or details.")
    if not isinstance(publication, bool):
        raise BadRequest("The publication choice must be true or false.")
    if max_cost_usd is not None and (
        isinstance(max_cost_usd, bool)
        or not isinstance(max_cost_usd, int | float)
        or not math.isfinite(max_cost_usd)
        or max_cost_usd < 0
    ):
        raise BadRequest("The spending limit must be a number of dollars, 0 or more.")
    if title is not None and (not isinstance(title, str) or len(title) > MAX_TITLE):
        raise BadRequest(f"The title must be text of up to {MAX_TITLE} characters.")
    if text is not None:
        if pdfs:
            raise BadRequest("Give the PDF of the paper or its text, not both.")
        if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MAX_TEXT:
            raise BadRequest("The text of the paper is longer than 4 MB.")
        return
    if not pdfs:
        raise BadRequest("Add the PDF of the paper.")
    for number, data in enumerate(pdfs):
        which = "The paper" if number == 0 else f"Supplementary file {number}"
        if not isinstance(data, bytes | bytearray) or not has_magic(bytes(data[:1024])):
            raise BadRequest(f"{which} is not a PDF.")
        if len(data) > MAX_FILE:
            raise BadRequest(f"{which} is larger than 20 MB.")
    if sum(len(d) for d in pdfs) > MAX_TOTAL:
        raise BadRequest("The files are larger than 200 MB together.")


async def draft(
    chosen: Model,
    emit: Emit,
    *,
    pdfs: Sequence[bytes] = (),
    text: str | None = None,
    title: str | None = None,
    mode: str = DEFAULT_MODE,
    task: str = "answers",
    publication: bool = False,
    known: Mapping[str, str] | None = None,
    max_cost_usd: float | None = None,
    run_seconds: float | None = None,
    call_seconds: float | None = None,
    http: httpx.AsyncClient | None = None,
    pdf_gate: asyncio.Semaphore | None = None,
) -> None:
    """Runs to the end and sends every event to `emit`.

    The first PDF is the paper and the others are supplements. `mode` is large, small or
    short-context, or an old pipeline number. `publication` asks the large model and short context
    modes for the title, authors and identifiers printed in the paper. `known` holds the details
    of a paper looked up by its identifier, and a warning says when its DOI or title is not on the
    first pages of the PDF. `max_cost_usd` is a spending limit,
    and it holds only for a model whose price is in models.json; without one the run has no cost.
    A server that runs several drafts passes one `http` client and one `pdf_gate` to all of them,
    so that only one PDF is read at a time. `run_seconds` and `call_seconds` are the longest the
    run and one call may take; time_limits() says what holds when they are not given.
    """
    _check(pdfs, text, title, mode, task, publication, max_cost_usd)
    try:
        run_limit, call_limit = time_limits(chosen, run_seconds, call_seconds)
    except Refused as refused:
        raise BadRequest(refused.message) from None
    details_schema()  # A changed schema file stops the run before anything is read.
    own_client = http is None
    client = http or new_http_client(call_limit)
    try:
        try:
            asker = _caller(client, chosen, call_limit)
        except Refused as refused:
            raise BadRequest(refused.message) from None
        except RunError as error:
            raise BadRequest(error.message) from None
        priced = max_cost_usd is not None and rate_for(chosen.name, now_utc()) is not None
        ledger = Ledger(chosen.name, float(max_cost_usd or 0), priced)
        with tempfile.TemporaryDirectory(prefix="dome-copilot-") as folder:
            paths = []
            for number, data in enumerate(pdfs):
                path = Path(folder) / f"{number}.pdf"
                path.write_bytes(bytes(data))
                paths.append(path)
            job = Job(
                caller=asker,
                ledger=ledger,
                pdf_gate=pdf_gate or asyncio.Semaphore(1),
                pdfs=paths,
                text=text,
                title=title,
                task=task,
                publication=publication,
                known={k: str(v) for k, v in known.items() if isinstance(v, str)}
                if known
                else None,
                thinking=chosen.thinking,
                run_seconds=run_limit,
            )
            await make(job, emit, mode_of(mode)).execute()
    finally:
        if own_client:
            await client.aclose()


async def context_of(chosen: Model, http: httpx.AsyncClient | None = None) -> int | None:
    """The most context the model takes, within its cap, where the service says it."""
    from .providers.catalog import load

    try:
        kind = load().get(chosen.provider.id).list_models
    except KeyError:
        kind = "openai"
    local = address.check(chosen.provider.base_url).local
    own_client = http is None
    client = http or new_http_client(60)
    try:
        found = await context_tokens(client, chosen.provider, chosen.key, chosen.name, kind, local)
    finally:
        if own_client:
            await client.aclose()
    limits = [n for n in (found, chosen.cap) if n]
    return min(limits) if limits else None


async def _characters(pdfs: Sequence[bytes], gate: asyncio.Semaphore) -> int | None:
    """The length of the text of the files, as a run reads them. None when one cannot be read."""
    total = 0
    with tempfile.TemporaryDirectory(prefix="dome-copilot-") as folder:
        for number, data in enumerate(pdfs):
            path = Path(folder) / f"{number}.pdf"
            path.write_bytes(bytes(data))
            try:
                async with gate:
                    found = await read_paper(path)
            except RunError:
                return None if number == 0 else total
            finally:
                path.unlink(missing_ok=True)
            total += sum(len(page) for page in found.pages)
            if total >= MAX_CHARACTERS:
                return MAX_CHARACTERS
    return total


async def choose_mode(
    chosen: Model,
    mode: str = DEFAULT_MODE,
    *,
    pdfs: Sequence[bytes] = (),
    text: str | None = None,
    pdf_gate: asyncio.Semaphore | None = None,
    http: httpx.AsyncClient | None = None,
) -> tuple[str, str | None]:
    """The mode that suits this paper in this model, by id, and a sentence when it was changed.

    When the service says how much context the model takes, the paper is measured with
    providers.probe.fits(). A paper that leaves too little room for one long answer is drafted
    one section at a time, in the small model mode. A paper longer than the model takes is read in
    passages, in the short context mode. Raises BadRequest, with how many tokens it needs, when not
    even a call of the short context mode fits. Without a known context the mode stays as asked.
    """
    mode = mode_of(mode)
    context = await context_of(chosen, http)
    if context is None:
        return mode, None
    if text is not None:
        size: int | None = len(text)
    else:
        size = await _characters(pdfs, pdf_gate or asyncio.Semaphore(1))
    if size is None:
        return mode, None  # The run itself says why the paper cannot be read.
    found = fits(size, context)
    if found.choice == "too_small":
        raise BadRequest(found.message)
    short, small = modes.SHORT_CONTEXT.id, modes.SMALL.id
    if found.choice == short and mode != short:
        return short, found.message
    if found.choice == small and mode == modes.LARGE.id:
        return small, found.message
    return mode, None
