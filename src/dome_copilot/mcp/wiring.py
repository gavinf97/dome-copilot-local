"""The seams between the MCP tools and the rest of the package.

Each function here is small on purpose. The tools call only these, so tests replace them with
`monkeypatch`. Nothing here logs or returns a key, a token or a provider's reply.
"""

import asyncio
from collections.abc import Mapping
from typing import Any

from .. import registry
from ..envnames import key_env_name
from ..providers import catalog
from ..sources import fulltext
from ..sources import resolve as lookup
from .errors import ToolError

# The fields of a catalogue entry that a tool shows. A catalogue holds no secrets, but this keeps
# anything added later from reaching a model by accident.
PROVIDER_FIELDS = (
    "id",
    "label",
    "adapter",
    "base_url",
    "json_mode",
    "key",
    "key_env",
    "key_url",
    "local",
    "list_models",
    "notes",
    "suggested",
    "docs",
)


def _listed(entry: catalog.Entry) -> dict[str, Any]:
    found: dict[str, Any] = {name: getattr(entry, name, None) for name in PROVIDER_FIELDS}
    found["key_env"] = key_env_name(entry.id)
    suggested = entry.suggested
    found["suggested"] = (
        {"model": suggested.model, "checked": suggested.checked.isoformat()} if suggested else None
    )
    return found


def providers() -> list[dict[str, Any]]:
    """The provider catalogue of providers.yml."""
    return [_listed(entry) for entry in catalog.load().entries]


async def resolve(identifier: str) -> dict[str, Any]:
    """A DOI, PMID or PMCID to its publication record. Empty when nothing was found."""
    found = await asyncio.to_thread(lookup.resolve, identifier, webpage=False)
    return {} if not found or "error" in found else dict(found)


async def open_text(identifier: str) -> dict[str, Any] | None:
    """The open full text of a paper as `{text, licence, source}`, or None when it has none."""
    found = await resolve(identifier)
    pmcid, doi = str(found.get("pmcid") or ""), str(found.get("doi") or "")
    if not pmcid and not doi:
        return None
    text, source = await asyncio.to_thread(fulltext.open_text, pmcid, doi)
    return {"text": text, "licence": None, "source": source} if text else None


def draft_payload(entry: Mapping[str, Any], evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    """What a save sends, from the Registry client itself, so a dry run shows exactly that."""
    try:
        return registry.working_payload(entry, evidence)
    except registry.RegistryError as error:
        raise ToolError(error.message) from None


async def save_to_registry(
    registry_url: str,
    token: str,
    entry: Mapping[str, Any],
    evidence: Mapping[str, Any] | None,
    entry_id: str | None,
) -> dict[str, Any]:
    """Saves the entry as a draft with the Registry client. Returns what was saved.

    A fault of the client is passed on as its own sentence, which never holds the token.
    """

    def save() -> registry.SaveResult:
        with registry.RegistryClient(registry_url, token) as client:
            return client.save_entry(entry, evidence, entry_id=entry_id)

    try:
        saved = await asyncio.to_thread(save)
    except registry.RegistryError as error:
        raise ToolError(error.message) from None
    return {
        "entryId": saved.entry_id,
        "url": saved.url,
        "saved": saved.saved,
        "refused": saved.refused,
        "blank": saved.blank,
        "duplicates": saved.duplicates,
    }
