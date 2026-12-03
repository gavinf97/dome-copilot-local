"""The seams between the MCP tools and the modules that other parts of the package provide.

Each function here is small on purpose. The tools call only these, so the names below are the one
place to change when the catalogue, the sources or the Registry client are renamed. Tests replace
them with `monkeypatch`.

Nothing here logs or returns a key, a token or a provider's reply.
"""

import dataclasses
import inspect
from collections.abc import Mapping
from typing import Any

from .errors import ToolError

# The fields of a catalogue entry that a tool may show. A catalogue holds no secrets, but this keeps
# anything added later from reaching a model by accident.
PROVIDER_FIELDS = (
    "id",
    "label",
    "adapter",
    "base_url",
    "json_mode",
    "local",
    "key_env",
    "key_url",
    "docs_url",
    "models_url",
    "suggested",
    "checked_on",
    "notes",
)


def _plain(item: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(item) and not isinstance(item, type):
        found = dataclasses.asdict(item)
    elif isinstance(item, Mapping):
        found = dict(item)
    else:
        found = {name: getattr(item, name) for name in PROVIDER_FIELDS if hasattr(item, name)}
    return {name: found[name] for name in PROVIDER_FIELDS if name in found}


async def _settle(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def providers() -> list[dict[str, Any]]:
    """The provider catalogue from `providers/catalog.py`, or the built-in hosts until it exists."""
    try:
        from ..providers import catalog  # type: ignore[attr-defined]
    except ImportError:
        catalog = None
    if catalog is not None:
        for name in ("load", "providers", "all_providers"):
            loader = getattr(catalog, name, None)
            if callable(loader):
                found = loader()
                items = found.values() if isinstance(found, Mapping) else found
                return [_plain(item) for item in items]
    from ..providers import KNOWN_PROVIDERS

    return [{**_plain(p), "local": False} for p in KNOWN_PROVIDERS.values()]


async def resolve(identifier: str) -> dict[str, Any]:
    """A DOI, PMID or PMCID to its publication record, from `dome_copilot.sources`."""
    try:
        from ..sources import resolve_publication  # type: ignore[attr-defined]
    except ImportError:
        raise ToolError(
            "Finding a paper by its identifier is not part of this build yet, so give the PDF."
        ) from None
    return dict(await _settle(resolve_publication(identifier)) or {})


async def open_text(identifier: str) -> dict[str, Any] | None:
    """The open full text of a paper, or None when it has none.

    The real function returns `{"text", "licence", "source"}`. The text may hold `[Page N]` marks.
    """
    try:
        from ..sources import fetch_open_text  # type: ignore[attr-defined]
    except ImportError:
        raise ToolError(
            "Fetching open text is not part of this build yet, so give the PDF."
        ) from None
    found = await _settle(fetch_open_text(identifier))
    return dict(found) if found else None


def draft_payload(entry: Mapping[str, Any], evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    """What a save sends for the working copy, as `PATCH /api/entries/:id/working` takes it.

    Uses the Registry client's own builder when it has one, so a dry run shows what a save sends.
    """
    try:
        from ..registry import client  # type: ignore[attr-defined]
    except ImportError:
        client = None
    builder = getattr(client, "working_payload", None) if client is not None else None
    if callable(builder):
        return dict(builder(entry, evidence))
    return local_payload(entry, evidence)


def local_payload(entry: Mapping[str, Any], evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    from ..core.fields import SECTIONS

    fields = (evidence or {}).get("fields") or {}
    answers = []
    for section, names in SECTIONS.items():
        values = entry.get(section) or {}
        for name in names:
            path = f"{section}/{name}"
            answer: dict[str, Any] = {
                "path": path,
                "value": values.get(name, ""),
                "source": "agent_skill",
            }
            proof = fields.get(path) or {}
            # Only a quote that was found in the paper goes with the answer.
            if proof.get("quoteVerified") is True and proof.get("quote"):
                answer["quote"] = proof["quote"]
                answer["page"] = proof.get("page")
            answers.append(answer)
    publication = dict(entry.get("publication") or {})
    return {"publication": publication, "answers": answers}


async def save_to_registry(
    registry_url: str,
    token: str,
    entry: Mapping[str, Any],
    evidence: Mapping[str, Any] | None,
    entry_id: str | None,
) -> dict[str, Any]:
    """Saves the entry as a draft with `registry/client.py`. Returns `{entryId, url}`.

    The lead rewires this to the client's real names. Any error from the client that has a
    `message` is passed on as that sentence, which never holds the token.
    """
    try:
        from ..registry.client import RegistryClient  # type: ignore[attr-defined]
    except ImportError:
        raise ToolError(
            "Saving to the Registry is not part of this build yet, so download the DOME JSON."
        ) from None
    client = RegistryClient(registry_url, token)
    try:
        saved = await _settle(client.save_draft(entry, evidence, entry_id=entry_id))
    except Exception as error:
        message = getattr(error, "message", None)
        if isinstance(message, str) and message:
            raise ToolError(message) from None
        raise
    finally:
        closing = getattr(client, "aclose", None) or getattr(client, "close", None)
        if callable(closing):
            await _settle(closing())
    found = _plain_saved(saved)
    return found


def _plain_saved(saved: Any) -> dict[str, Any]:
    if isinstance(saved, Mapping):
        return {"entryId": saved.get("entryId") or saved.get("id"), "url": saved.get("url")}
    return {
        "entryId": getattr(saved, "entry_id", None) or getattr(saved, "id", None),
        "url": getattr(saved, "url", None),
    }
