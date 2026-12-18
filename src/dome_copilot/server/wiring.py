"""The real services behind the local server: the providers, the draft, the entry and the Registry.

`app.default_services()` uses `RealServices`. Every fault becomes a ServiceError with a plain
sentence, which never holds a key, a token, a provider's reply or paper text.

The provider list is `providers.yml` through `providers.catalog`, the model list comes from
`providers.models`, and Test connection is `providers.probe`.
"""

import asyncio
import hashlib
import secrets
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from .. import draft as library
from .. import entry as entries
from .. import registry
from ..core.errors import RunError
from ..envnames import key_env_name
from ..providers import Refused, address, catalog, models, new_http_client, probe
from ..sources import fulltext, openaccess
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

# What the page calls each adapter of providers.yml.
ADAPTER_NAMES = {"openai": "openai_compatible", "anthropic": "anthropic", "ollama": "ollama"}
MAX_TUNED = 50
_SALT = secrets.token_bytes(32)


# The logo of a provider is static/logos/<id>.svg. The page shows its first letter without one.
LOGOS = Path(__file__).parent / "static" / "logos"


def _listed(entry: catalog.Entry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "label": entry.label,
        "adapter": ADAPTER_NAMES[entry.adapter],
        "base_url": entry.base_url,
        "key": entry.key,
        "key_url": entry.key_url,
        "local": entry.local,
        "notes": entry.notes,
        "key_env": key_env_name(entry.id),
        "main": entry.main,
        "open_list": entry.open_list,
        "lists": entry.list_models != "none",
        "models": list(entry.known.models) if entry.known else [],
        "logo": (LOGOS / f"{entry.id}.svg").is_file(),
    }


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


def _model(choice: ModelChoice) -> library.Model:
    try:
        return library.model(
            choice.base_url, choice.model, choice.key, provider=choice.provider, cap=choice.cap
        )
    except library.BadRequest as bad:
        raise ServiceError(bad.message) from None


class RealServices:
    demo = False

    def __init__(self) -> None:
        # Only one PDF is read at a time, whatever the number of runs.
        self._pdf_gate = asyncio.Semaphore(1)
        # What Test connection found for each model, so a run asks in the way that worked.
        self._tuned: dict[tuple[str, ...], probe.ProbeResult] = {}

    # The provider list, the model list and the probe.

    def list_providers(self) -> list[dict[str, Any]]:
        return [_listed(entry) for entry in catalog.load().entries]

    def _entry(self, provider: str) -> catalog.Entry:
        try:
            return catalog.load().get(provider)
        except KeyError:
            raise ServiceError("Pick a provider from the list.") from None

    async def list_models(self, provider: str, base_url: str, key: str) -> list[str]:
        """The names the service lists now. Empty when it does not list them."""
        entry = self._entry(provider)
        try:
            base = entry.address(base_url)
        except Refused as refused:
            raise ServiceError(refused.message) from None
        http = new_http_client(models.LIST_SECONDS)
        try:
            found = await models.list_models(
                http,
                entry.list_models,
                base,
                key,
                adapter=entry.adapter,
                local=address.check(base).local,
            )
        except RunError as error:
            if error.code == "internal":
                return []  # The page then asks for the name to be typed.
            raise ServiceError(
                error.message, 502 if error.code == "provider_down" else 400
            ) from None
        finally:
            await http.aclose()
        return [m.id for m in found.models]

    async def probe(self, choice: ModelChoice) -> ProbeResult:
        """One short request through providers.probe, which says whether the model answers, how
        it gives JSON, and how much context it takes where the service says it."""
        entry = self._entry(choice.provider)
        try:
            chosen = library.model(
                choice.base_url, choice.model, choice.key, provider=choice.provider, cap=choice.cap
            )
        except library.BadRequest as bad:
            return ProbeResult(False, False, message=bad.message)
        local = address.check(chosen.provider.base_url).local
        http = new_http_client(probe.LOCAL_PROBE_SECONDS if local else probe.PROBE_SECONDS)
        try:
            found = await probe.probe(
                http,
                chosen.provider,
                chosen.key,
                chosen.name,
                list_kind=entry.list_models,
                local=local,
            )
        finally:
            await http.aclose()
        if found.ok:
            if len(self._tuned) >= MAX_TUNED:
                self._tuned.clear()
            self._tuned[_tuning(choice, chosen)] = found
        limits = [n for n in (found.context_tokens, choice.cap) if n]
        mode = found.json_mode
        message = found.message
        if found.ok and mode is not None:
            message = f"{chosen.name} answered {probe.MODE_WORDS[mode]}."
        return ProbeResult(
            ok=found.ok,
            reachable=found.reachable,
            key_accepted=found.key_accepted,
            json_mode=None if mode is None else mode != "none",
            context_size=min(limits) if limits else None,
            message=message,
        )

    # The paper.

    async def resolve(self, identifier: str) -> Resolved:
        """The details from the public services, and the open text when there is one."""
        given = identifier.strip()
        if not lookup.IDENTIFIER.fullmatch(given):
            raise ServiceError("Enter a DOI, a PMID or a PMCID, such as 10.1234/abc or PMC123456.")
        found = await asyncio.to_thread(lookup.publication, given)
        if found is None:
            raise ServiceError(
                "No paper was found for this identifier, so check it or add the PDF.", 404
            )
        publication = {k: found[k] for k in PUBLICATION_FIELDS}
        # The text and the licence come from two services, so they are asked at once.
        opened, facts = await asyncio.gather(
            asyncio.to_thread(fulltext.open_paper, publication["pmcid"], publication["doi"]),
            asyncio.to_thread(
                openaccess.access, publication["pmcid"], publication["pmid"], publication["doi"]
            ),
        )
        name, deed = openaccess.licence(facts.code if facts else None, opened.licence_url)
        text = opened.text
        if text and len(text.encode("utf-8", "replace")) > library.MAX_TEXT:
            text = None  # Too long to draft from, so it is not held.
        return Resolved(
            publication,
            text=text,
            source=opened.source or found["source"] or None,
            licence=name,
            licence_url=deed,
            open_access=facts.open_access if facts else None,
            open_pdf=bool(facts and facts.open_pdf),
        )

    async def paper_pdf(self, found: Resolved) -> bytes:
        """The open PDF from PMC, never for a paper without an open licence."""
        pmcid = found.publication.get("pmcid", "")
        if not found.open_pdf or not pmcid:
            raise ServiceError(openaccess.NOT_OPEN, 409)
        try:
            return await asyncio.to_thread(openaccess.pdf, pmcid)
        except openaccess.NoPdf as failed:
            status = {openaccess.NOT_OPEN: 409, openaccess.TOO_LARGE: 413}.get(failed.reason, 502)
            raise ServiceError(failed.reason, status) from None

    # The run.

    async def start_run(self, request: RunRequest, emit: Emit) -> None:
        """Runs the draft with the key of this run: typed on the page, else saved, else set in
        the environment. The server has chosen it already, in `request.choice.key`."""
        choice = request.choice
        chosen = _model(choice)
        tested = self._tuned.get(_tuning(choice, chosen))
        if tested is not None:
            chosen = replace(chosen, provider=probe.tuned(chosen.provider, tested))
        try:
            # When the service says how much context the model takes, the paper is measured
            # first, and a paper that would not leave room for all answers at once is drafted
            # one section at a time. One that does not fit at all is refused with its size.
            pipeline, note = await library.choose_pipeline(
                chosen,
                request.pipeline,
                pdfs=request.pdfs,
                text=request.text,
                pdf_gate=self._pdf_gate,
            )
            if note:
                await emit({"type": "error", "code": "too_long", "message": note, "fatal": False})
            await library.draft(
                chosen,
                emit,
                pdfs=request.pdfs,
                text=request.text,
                title=request.title,
                pipeline=pipeline,
                publication=request.publication is None,
                known=request.publication if request.pdfs else None,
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
        )

    async def registry_test(self, registry_url: str, token: str) -> RegistryCheck:
        """One cheap read with the token, through the Registry client."""

        def check() -> None:
            with registry.client_for(registry_url, token) as client:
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
        entry_id: str | None = None,
    ) -> Saved:
        """Saves the answers as agent drafts. A blank answer is left out by the client.

        With `entry_id` the draft of an earlier save is filled again, so saving twice makes one
        draft. When that draft is gone from the Registry, a new one is made."""
        made = await self.export(answers, publication, run)

        def save() -> registry.SaveResult:
            with registry.client_for(registry_url, token) as client:
                if entry_id:
                    try:
                        return client.save_entry(made.entry, made.evidence, entry_id=entry_id)
                    except registry.NotFound:
                        pass
                return client.save_entry(made.entry, made.evidence)

        try:
            result = await asyncio.to_thread(save)
        except registry.Unprocessable as error:
            raise ServiceError(
                error.with_problems(), _status(error), entry_id=error.entry_id or entry_id
            ) from None
        except registry.RegistryError as error:
            raise ServiceError(
                error.message, _status(error), entry_id=error.entry_id or entry_id
            ) from None
        if registry.is_deposit_token(token):
            return Saved(result.entry_id, result.url, _deposited_message(result))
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


def _deposited_message(result: registry.SaveResult) -> str:
    said = [
        "The entry is saved to your DOME Registry account as private, so check it on the "
        "website. A curator publishes it after the usual check."
    ]
    blank = len(result.blank)
    if blank == 1:
        said.append("1 answer was blank.")
    elif blank:
        said.append(f"{blank} answers were blank.")
    return " ".join(said)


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


def _tuning(choice: ModelChoice, chosen: library.Model) -> tuple[str, ...]:
    """Which model a probe result belongs to: the provider, its address, the model name and a
    fingerprint of the key, because two keys can have different rights."""
    key = hashlib.blake2b(choice.key.encode(), key=_SALT).hexdigest()
    return choice.provider, chosen.provider.base_url, chosen.name, key
