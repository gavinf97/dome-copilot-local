"""Draft DOME answers from a paper. The one entry point for the server, the command line and tests.

    found = model("http://localhost:11434/v1", "qwen3:8b")
    await draft(found, emit, pdfs=[paper_bytes])

`emit` receives each event as a dict, in the shape of contracts/copilot-events.md in DOME
Registry v3. A fault in the run is an `error` event. Only a bad request raises, before anything
is read or sent.
"""

import asyncio
import math
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .core.cost import Ledger, now_utc, rate_for
from .core.details import schema as details_schema
from .core.errors import RunError
from .core.pdf import has_magic
from .core.pipeline2 import make, prompt_version
from .core.run import Job
from .providers import Caller, Provider, Refused, new_http_client, provider_for

Emit = Callable[[dict[str, Any]], Awaitable[None]]

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
MAX_TEXT = 4 * 1024 * 1024
MAX_TITLE = 1000
PIPELINES = ("1", "2")
TASKS = ("answers", "details")
DEFAULT_PIPELINE = "2"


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


def model(base_url: str, name: str, key: str = "", *, thinking: bool = False) -> Model:
    """A model at a typed address, with the profile of its host when the host is a known one."""
    try:
        return Model(provider_for(base_url), name, key, thinking)
    except Refused as refused:
        raise BadRequest(refused.message) from None


def version(pipeline: str = DEFAULT_PIPELINE) -> str:
    """The prompt version that a run of this pipeline reports in `started`."""
    return prompt_version(pipeline)


def _check(
    pdfs: Sequence[bytes],
    text: str | None,
    title: str | None,
    pipeline: str,
    task: str,
    publication: Any,
    max_cost_usd: Any,
) -> None:
    if pipeline not in PIPELINES:
        raise BadRequest("The pipeline must be 1 or 2.")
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
    pipeline: str = DEFAULT_PIPELINE,
    task: str = "answers",
    publication: bool = False,
    max_cost_usd: float | None = None,
    http: httpx.AsyncClient | None = None,
    pdf_gate: asyncio.Semaphore | None = None,
) -> None:
    """Runs to the end and sends every event to `emit`.

    The first PDF is the paper and the others are supplements. `publication` asks pipeline 2 for
    the title, authors and identifiers printed in the paper. `max_cost_usd` is a spending limit,
    and it holds only for a model whose price is in models.json; without one the run has no cost.
    A server that runs several drafts passes one `http` client and one `pdf_gate` to all of them,
    so that only one PDF is read at a time.
    """
    _check(pdfs, text, title, pipeline, task, publication, max_cost_usd)
    details_schema()  # A changed schema file stops the run before anything is read.
    own_client = http is None
    client = http or new_http_client()
    try:
        try:
            caller = Caller(
                client, chosen.provider, chosen.key, chosen.name, thinking=chosen.thinking
            )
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
                caller=caller,
                ledger=ledger,
                pdf_gate=pdf_gate or asyncio.Semaphore(1),
                pdfs=paths,
                text=text,
                title=title,
                task=task,
                publication=publication,
                thinking=chosen.thinking,
            )
            await make(job, emit, pipeline).execute()
    finally:
        if own_client:
            await client.aclose()
