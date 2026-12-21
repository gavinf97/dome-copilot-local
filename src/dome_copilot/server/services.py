"""The one seam between the local server and the rest of the package.

The server never calls the Copilot core, the providers or the Registry client directly. It calls an
object with the methods of `Services` below. `FakeServices` in `fakes.py` stands in for tests and
for a demonstration, and the real object wires `providers`, `sources`, `draft`, `entry` and
`registry`.

Every method raises `ServiceError` with a plain sentence for the person when it cannot do its job.
That sentence is shown as it is, so it never holds a key, a token, a provider's reply or paper text.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

# The one list of fields is in the core. The rest of the server imports it from here.
from ..core.fields import NULL_TEXT as NULL_TEXT
from ..core.fields import PATHS as PATHS
from ..core.fields import SECTION_LABELS as SECTION_LABELS
from ..core.fields import SECTIONS as SECTIONS

Emit = Callable[[dict[str, Any]], Awaitable[None]]
PUBLICATION_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid", "pmcid")


class ServiceError(Exception):
    """A plain sentence for the person, and the HTTP status the server answers with."""

    def __init__(self, message: str, status: int = 400, *, entry_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        # A Registry draft that was made before the fault, for the page to send again.
        self.entry_id = entry_id


@dataclass(frozen=True)
class ModelChoice:
    """The model a person picked. `key` is empty for a provider that needs none."""

    provider: str
    model: str
    base_url: str
    key: str = field(default="", repr=False)
    # The context limit for Ollama, in tokens, set because of the memory of the computer.
    cap: int | None = None


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    reachable: bool
    key_accepted: bool | None = None
    json_mode: bool | None = None
    context_size: int | None = None
    message: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "reachable": self.reachable,
            "keyAccepted": self.key_accepted,
            "jsonMode": self.json_mode,
            "contextSize": self.context_size,
            "message": self.message,
        }


@dataclass(frozen=True)
class Resolved:
    """What an identifier gave. `text` is the open full text, or None when there is none.

    `licence` is the name of the paper's licence, such as "CC BY 4.0", and `licence_url` the
    address of its deed. `open_access` is None when it could not be checked. `open_pdf` is true
    when the paper is open access under a Creative Commons licence and has a PDF to download."""

    publication: dict[str, str]
    text: str | None = field(default=None, repr=False)
    licence: str | None = None
    source: str | None = None
    licence_url: str | None = None
    open_access: bool | None = None
    open_pdf: bool = False


@dataclass
class RunRequest:
    """One run. `pdfs` holds the bytes of each file, and the first is the paper."""

    run_id: str
    choice: ModelChoice
    # How Copilot drafts: large, small or short-context.
    mode: str = "large"
    pdfs: list[bytes] = field(default_factory=list, repr=False)
    text: str | None = field(default=None, repr=False)
    title: str | None = None
    # Known from an identifier. When it is None the run reads the details from the paper.
    publication: dict[str, str] | None = None


@dataclass(frozen=True)
class Answer:
    """One of the 21 answers as the person left it on the Check screen."""

    path: str
    value: str
    quote: str | None = None
    page: int | None = None
    document: int = 0
    quote_verified: bool = False
    edited: bool = False


@dataclass(frozen=True)
class RunInfo:
    """What the page knows about the run that drafted the answers."""

    provider: str = ""
    model: str = ""
    prompt_version: str = ""
    warnings: tuple[dict[str, Any], ...] = ()
    reviews: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class Exported:
    entry: dict[str, Any]
    evidence: dict[str, Any]


@dataclass(frozen=True)
class RegistryCheck:
    ok: bool
    message: str
    account: str | None = None
    expires: str | None = None


@dataclass(frozen=True)
class Saved:
    entry_id: str
    url: str
    message: str = ""


class Services(Protocol):
    """What the server needs. The lead wires the real modules behind these methods."""

    #: True only for the stand-in, so the page can say that nothing is real.
    demo: bool

    def list_providers(self) -> list[dict[str, Any]]:
        """The catalogue: id, label, adapter, base_url, key, key_url, local, notes, key_env."""
        ...

    async def list_models(self, provider: str, base_url: str, key: str) -> list[str]:
        """The model names the provider offers now. Empty when it does not list them."""
        ...

    async def probe(self, choice: ModelChoice) -> ProbeResult:
        """One tiny request that says whether the model answers, and how."""
        ...

    async def resolve(self, identifier: str) -> Resolved:
        """A DOI, PMID or PMCID to its publication details, open full text and licence."""
        ...

    async def paper_pdf(self, found: Resolved) -> bytes:
        """The open PDF of a paper that `resolve` found with `open_pdf`, in memory only."""
        ...

    async def start_run(self, request: RunRequest, emit: Emit) -> None:
        """Runs to the end and sends each event in the shape of contracts/copilot-events.md.

        Faults become `error` events. Only a cancel gets out, as asyncio.CancelledError.
        """
        ...

    async def cancel(self, run_id: str) -> None:
        """Called after the server has cancelled the run's task, for any cleaning up."""
        ...

    async def export(
        self, answers: list[Answer], publication: Mapping[str, str], run: RunInfo
    ) -> Exported:
        """A DOME v1.0.0 document and its evidence. The server makes the report and table."""
        ...

    async def registry_test(self, registry_url: str, token: str) -> RegistryCheck:
        """Whether the Registry answers and accepts the token."""
        ...

    async def registry_save(
        self,
        registry_url: str,
        token: str,
        answers: list[Answer],
        publication: Mapping[str, str],
        run: RunInfo,
        entry_id: str | None = None,
    ) -> Saved:
        """Saves the answers as a draft that the person then checks and submits on the website.

        With `entry_id`, the draft made by an earlier save of the same run is filled again."""
        ...
