"""The real services behind the local server: the providers, the draft, the entry and the Registry.

`app.default_services()` uses `RealServices`. Every fault becomes a ServiceError with a plain
sentence, which never holds a key, a token, a provider's reply or paper text.

Two parts are stand-ins until the providers pass, which replaces them:

- `list_providers` reads `providers/catalog_stub.py`, which `providers.yml` replaces.
- `list_models` and `probe` are written here, and move to `providers/models.py` and
  `providers/probe.py`.
"""

import asyncio
import json
import re
from collections.abc import Mapping
from typing import Any

import httpx

from .. import draft as library
from .. import entry as entries
from .. import registry
from ..core.errors import RunError
from ..providers import Call, Caller, LostCall, Refused, catalog_stub, new_http_client, provider_for
from ..providers.caller import ANTHROPIC_VERSION, MODEL_ID
from ..sources import fulltext
from ..sources import resolve as lookup
from . import report
from .services import (
    PUBLICATION_FIELDS,
    Answer,
    Emit,
    Exported,
    ModelChoice,
    ProbeResult,
    RegistryCheck,
    Resolved,
    RunInfo,
    RunRequest,
    Saved,
    ServiceError,
)

MODELS_SECONDS = 30.0
PROBE_SECONDS = 120.0
MAX_LIST = 2 * 1024 * 1024
MAX_MODELS = 500
# A DOI, a PMID or a PMCID, alone or in a doi.org or PubMed address. Nothing else is looked up.
IDENTIFIER = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/\S+|PMC\d{1,9}|\d{1,9}"
    r"|https?://pubmed\.ncbi\.nlm\.nih\.gov/\d{1,9}/?",
    re.IGNORECASE,
)
NOT_ANSWERING = "The provider is not answering, so check the address and that it is running."
PROBE = Call(
    system="You check that a connection works. Reply with JSON only.",
    paper="This is a test of the connection, with no paper.",
    task='Reply with the JSON object {"ok": true} and nothing else.',
    schema={
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    },
    max_tokens=64,
)


async def _short_wait(seconds: float) -> None:
    """A probe waits at most a second between tries, so the person is not kept waiting."""
    await asyncio.sleep(min(seconds, 1.0))


def _events(answers: list[Answer], run: RunInfo) -> list[dict[str, Any]]:
    """The answers on the Check screen as the events of a finished run, for entry.build."""
    events: list[dict[str, Any]] = [
        {"type": "started", "model": run.model, "promptVersion": run.prompt_version}
    ]
    for answer in answers:
        kept = not answer.edited and bool(answer.quote)
        events.append(
            {
                "type": "answer",
                "path": answer.path,
                "value": answer.value,
                "quote": answer.quote if kept else None,
                "page": answer.page if kept else None,
                "document": answer.document,
                "quoteVerified": answer.quote_verified if kept else False,
            }
        )
    events.append({"type": "done", "answers": len(answers)})
    return events


class RealServices:
    demo = False

    def __init__(self) -> None:
        # Only one PDF is read at a time, whatever the number of runs.
        self._pdf_gate = asyncio.Semaphore(1)

    # The provider list, the model list and the probe. The providers pass replaces these.

    def list_providers(self) -> list[dict[str, Any]]:
        return catalog_stub.providers()

    def _entry(self, provider: str) -> dict[str, Any]:
        found = next((p for p in self.list_providers() if p["id"] == provider), None)
        if found is None:
            raise ServiceError("Pick a provider from the list.")
        return found

    async def list_models(self, provider: str, base_url: str, key: str) -> list[str]:
        """The names from a plain GET {base}/models. Empty when the provider lists none."""
        chosen = self._entry(provider)
        if not base_url:
            raise ServiceError("Add the address of the model.")
        try:
            base = provider_for(base_url).base_url
        except Refused as refused:
            raise ServiceError(refused.message) from None
        headers = {"Accept": "application/json"}
        if chosen["adapter"] == "anthropic":
            if key:
                headers |= {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
        elif key:
            headers["Authorization"] = f"Bearer {key}"
        http = new_http_client(MODELS_SECONDS)
        try:
            async with http.stream("GET", f"{base}/models", headers=headers) as response:
                status = response.status_code
                body = bytearray()
                async for chunk in response.aiter_bytes(65_536):
                    body += chunk
                    if len(body) > MAX_LIST:
                        return []
        except httpx.HTTPError:
            raise ServiceError(NOT_ANSWERING, 502) from None
        finally:
            await http.aclose()
        if status in (401, 403):
            raise ServiceError("The provider did not accept your key, so check it.")
        if status != 200:
            return []
        return _names(bytes(body))

    async def probe(self, choice: ModelChoice) -> ProbeResult:
        """One tiny call through Caller, which says whether the model answers and how."""
        if not choice.base_url:
            return ProbeResult(False, False, message="Add the address of the model.")
        try:
            chosen = library.model(choice.base_url, choice.model, choice.key)
        except library.BadRequest as bad:
            return ProbeResult(False, False, message=bad.message)
        http = new_http_client(PROBE_SECONDS)
        try:
            asker = Caller(
                http,
                chosen.provider,
                chosen.key,
                chosen.name,
                call_seconds=PROBE_SECONDS,
                sleep=_short_wait,
            )
            completion = await asker.ask(PROBE)
        except LostCall as lost:
            return _probe_fault(lost.error)
        except RunError as error:
            return _probe_fault(error)
        finally:
            await http.aclose()
        try:
            json_mode: bool | None = isinstance(json.loads(completion.text), dict)
        except ValueError:
            json_mode = None if completion.cut_short else False
        said = "answered and can return JSON." if json_mode else "answered."
        return ProbeResult(
            ok=True,
            reachable=True,
            key_accepted=True if choice.key else None,
            json_mode=json_mode,
            message=f"{chosen.name} {said}",
        )

    # The paper.

    async def resolve(self, identifier: str) -> Resolved:
        """The details from the public services, and the open text when there is one."""
        given = identifier.strip()
        if not IDENTIFIER.fullmatch(given):
            raise ServiceError("Enter a DOI, a PMID or a PMCID, such as 10.1234/abc or PMC123456.")
        found = await asyncio.to_thread(lookup.resolve, given, webpage=False)
        if "error" in found:
            raise ServiceError(
                "No paper was found for this identifier, so check it or add the PDF.", 404
            )
        publication = {k: str(found.get(k) or "").strip() for k in PUBLICATION_FIELDS}
        text, source = await asyncio.to_thread(
            fulltext.open_text, publication["pmcid"], publication["doi"]
        )
        return Resolved(publication, text=text, source=source or found.get("source"))

    # The run.

    async def start_run(self, request: RunRequest, emit: Emit) -> None:
        """Runs the draft with the key of this run: typed on the page, else saved, else set in
        the environment. The server has chosen it already, in `request.choice.key`."""
        choice = request.choice
        try:
            chosen = library.model(choice.base_url, choice.model, choice.key)
            await library.draft(
                chosen,
                emit,
                pdfs=request.pdfs,
                text=request.text,
                title=request.title,
                pipeline=request.pipeline,
                publication=request.publication is None,
                pdf_gate=self._pdf_gate,
            )
        except library.BadRequest as bad:
            raise ServiceError(bad.message) from None

    async def cancel(self, run_id: str) -> None:
        """Nothing is left to clean: the draft stops with its task and removes its files."""

    # The files and the Registry.

    async def export(
        self, answers: list[Answer], publication: Mapping[str, str], run: RunInfo
    ) -> Exported:
        try:
            made = entries.build(_events(answers, run), publication=publication)
            entries.validate(made.entry)
        except entries.Invalid as invalid:
            # The paths only: a message of the schema check can quote an answer.
            where = sorted({p.split(":", 1)[0] for p in invalid.problems})
            raise ServiceError(
                "The answers do not fit DOME schema v1.0.0, so check "
                f"{', '.join(where[:5]) or 'them'} and try again."
            ) from None
        return Exported(
            entry=made.entry,
            evidence=report.evidence(answers, run),
            report=report.markdown(answers, publication, run),
        )

    async def registry_test(self, registry_url: str, token: str) -> RegistryCheck:
        """One cheap read with the token, through the Registry client."""

        def check() -> None:
            with registry.RegistryClient(registry_url, token) as client:
                client.whoami_check()

        try:
            await asyncio.to_thread(check)
        except registry.RegistryError as error:
            return RegistryCheck(False, error.message)
        return RegistryCheck(True, "The Registry accepted your token.")

    async def registry_save(
        self,
        registry_url: str,
        token: str,
        answers: list[Answer],
        publication: Mapping[str, str],
        run: RunInfo,
    ) -> Saved:
        """Saves the answers as agent drafts. A blank answer is left out by the client."""
        made = await self.export(answers, publication, run)

        def save() -> registry.SaveResult:
            with registry.RegistryClient(registry_url, token) as client:
                return client.save_entry(made.entry, made.evidence)

        try:
            result = await asyncio.to_thread(save)
        except registry.RegistryError as error:
            raise ServiceError(error.message, _status(error)) from None
        return Saved(result.entry_id, result.url, _saved_message(result))


def _status(error: Exception) -> int:
    """The status the page gets for a Registry fault. Never 401, which the page reads as its own
    start-up token being refused."""
    if isinstance(error, registry.Conflict):
        return 409
    if isinstance(error, registry.RateLimited):
        return 429
    if isinstance(error, registry.Unreachable | registry.ServerFault):
        return 502
    return 400


def _saved_message(result: registry.SaveResult) -> str:
    said = ["The answers are saved as a draft, so check and accept them on the website."]
    kept, blank = len(result.refused), len(result.blank)
    if kept == 1:
        said.append("1 answer that a person wrote or accepted stayed as it was.")
    elif kept:
        said.append(f"{kept} answers that a person wrote or accepted stayed as they were.")
    if blank == 1:
        said.append("1 blank answer was not sent.")
    elif blank:
        said.append(f"{blank} blank answers were not sent.")
    if result.duplicates:
        said.append("The Registry has other entries for this paper, so check them too.")
    return " ".join(said)


def _probe_fault(error: RunError) -> ProbeResult:
    if error.code == "provider_down":
        return ProbeResult(False, False, message=error.message)
    if error.code == "key_refused":
        return ProbeResult(False, True, False, message=error.message)
    if error.code == "quota":
        return ProbeResult(False, True, True, message=error.message)
    return ProbeResult(False, True, message=error.message)


def _names(body: bytes) -> list[str]:
    """The model ids of an OpenAI or Anthropic style list. Anything else is left out."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return []
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    ids = [item.get("id") for item in items if isinstance(item, dict)]
    names = [i for i in ids if isinstance(i, str) and MODEL_ID.fullmatch(i)]
    return sorted(dict.fromkeys(names))[:MAX_MODELS]
