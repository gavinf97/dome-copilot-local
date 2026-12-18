"""Saves an entry to the current DOME Registry (registry.dome-ml.org) with a deposition token.

A person makes a deposition token (`dome_...`) under Deposition tokens in their DOME Registry menu.
It lasts 7 to 90 days and can only add private entries for its owner: it cannot change, publish
or delete anything. The Registry marks the entry as made with AI, as its own Copilot page does,
and a curator publishes it after the usual check.

This Registry keeps one text per field and no quotes, so the quotes and pages of the evidence
are not sent. It cannot change an entry through a token either, so an entry is saved once and
then finished on the website.

DOME Registry v3 uses personal tokens (`drs_...`) and `client.RegistryClient` instead.
`client_for` picks the right one from the token. The token is never shown: not in `repr`, not
in an error message, not in a log.
"""

import re
from collections.abc import Mapping
from typing import Any

import httpx

from .. import __version__
from ..core.fields import SECTIONS
from .client import (
    MAX_TAG,
    MAX_TAGS,
    MAX_VALUE,
    TIMEOUT,
    TOKEN_FORM,
    RegistryClient,
    SaveResult,
    _Bearer,
    answers_from_entry,
    error_for,
    registry_address,
)
from .errors import BadToken, Conflict, InvalidInput, ServerFault, TokenRefused, Unreachable

# The form of a deposition token, from dome-registry-ws/src/deposit-token/deposit-token.service.ts.
DEPOSIT_TOKEN_FORM = re.compile(r"dome_[A-Za-z0-9_-]{43}")
# Pages of the website: where tokens are made, and an entry.
TOKENS_PAGE = "/tokens"
ENTRY_PAGE = "/review/{id}"
ENTRY_ID_FORM = re.compile(r"[A-Za-z0-9_-]{1,64}")
PUBLICATION_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid", "pmcid")


def is_deposit_token(token: object) -> bool:
    return isinstance(token, str) and DEPOSIT_TOKEN_FORM.fullmatch(token.strip()) is not None


def is_any_token(token: object) -> bool:
    """A v3 personal token (drs_) or a deposition token of the current Registry (dome_)."""
    text = token.strip() if isinstance(token, str) else ""
    return TOKEN_FORM.fullmatch(text) is not None or DEPOSIT_TOKEN_FORM.fullmatch(text) is not None


def client_for(base_url: str, token: str, **options: Any) -> "RegistryClient | DepositClient":
    """The client for this token: a deposition token goes to the current Registry, a personal token
    (drs_) to DOME Registry v3."""
    # Looked up on the package each time, so that a test can stand a fake client in its place.
    from .. import registry

    if is_deposit_token(token):
        return registry.DepositClient(base_url, token, **options)
    return registry.RegistryClient(base_url, token, **options)


def deposit_payload(
    entry: Mapping[str, Any], evidence: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The body of `POST /api/deposit` for a DOME v1.0.0 document. Every field is text."""
    answers = {a.path: a.value.strip()[:MAX_VALUE] for a in answers_from_entry(entry, evidence)}
    body: dict[str, Any] = {
        section: {name: answers.get(f"{section}/{name}", "") for name in names}
        for section, names in SECTIONS.items()
    }
    given = entry.get("publication")
    given = given if isinstance(given, Mapping) else {}
    publication: dict[str, Any] = {}
    for name in PUBLICATION_FIELDS:
        value = given.get(name)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            publication[name] = str(value).strip()[:MAX_VALUE]
        else:
            publication[name] = ""
    tags = given.get("tags") or entry.get("tags") or []
    if isinstance(tags, str):
        tags = tags.split(",")
    publication["tags"] = [
        t.strip() for t in tags if isinstance(t, str) and t.strip() and len(t.strip()) <= MAX_TAG
    ][:MAX_TAGS]
    if not publication["title"]:
        raise InvalidInput("The entry has no title, so add the title of the paper and try again.")
    body["publication"] = publication
    return body


class DepositClient:
    """Calls the current DOME Registry with a deposition token. Use it in a `with` block."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout = TIMEOUT,
    ) -> None:
        self.site = registry_address(base_url)
        token = token.strip() if isinstance(token, str) else ""
        if not DEPOSIT_TOKEN_FORM.fullmatch(token):
            raise BadToken(
                "This does not look like a deposition token, which starts with dome_, so copy it "
                f"again from {self.account_url}."
            )
        self._http = httpx.Client(
            base_url=f"{self.site}/api",
            auth=_Bearer(token),
            timeout=timeout,
            transport=transport,
            # A redirect could carry the token to another host.
            follow_redirects=False,
            headers={
                "Accept": "application/json",
                "User-Agent": f"dome-copilot-local/{__version__}",
            },
        )

    def __repr__(self) -> str:
        return f"DepositClient(site={self.site!r}, token=<hidden>)"

    __str__ = __repr__

    def __enter__(self) -> "DepositClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    @property
    def account_url(self) -> str:
        """Where the person makes a deposition token."""
        return f"{self.site}{TOKENS_PAGE}"

    def draft_url(self, entry_id: str) -> str:
        """The entry on the website, where the person checks it."""
        text = entry_id.strip() if isinstance(entry_id, str) else ""
        if not ENTRY_ID_FORM.fullmatch(text):
            raise InvalidInput("This is not the id of a Registry entry, so check it.")
        return f"{self.site}{ENTRY_PAGE.format(id=text)}"

    def whoami_check(self) -> int:
        """Checks the token with one cheap read. This Registry does not count entries, so 0."""
        self._call("GET", "/deposit")
        return 0

    def whoami(self) -> dict[str, str]:
        """The name and ORCID of the person the token belongs to."""
        found = self._call("GET", "/deposit")
        found = found if isinstance(found, Mapping) else {}
        return {k: str(found.get(k) or "") for k in ("name", "orcid")}

    deposit_payload = staticmethod(deposit_payload)

    def save_entry(
        self,
        entry: Mapping[str, Any],
        evidence: Mapping[str, Any] | None = None,
        *,
        entry_id: str | None = None,
        change_note: str | None = None,
    ) -> SaveResult:
        """Saves the document as a new private entry. A token cannot change an entry, so with
        `entry_id` nothing is sent and the person is sent to the entry on the website."""
        if entry_id:
            raise Conflict(
                "This entry is already in DOME Registry, and a deposition token cannot change it, "
                f"so make further changes on the website at {self.draft_url(entry_id)}."
            )
        body = deposit_payload(entry, evidence)
        saved = self._call("POST", "/deposit", json=body)
        shortid = saved.get("shortid") if isinstance(saved, Mapping) else None
        if not isinstance(shortid, str) or not ENTRY_ID_FORM.fullmatch(shortid):
            raise ServerFault(
                "The Registry saved the entry but did not say where, so look for it on the "
                "website before you save again."
            )
        paths = [f"{s}/{n}" for s, names in SECTIONS.items() for n in names]
        return SaveResult(
            entry_id=shortid,
            url=self.draft_url(shortid),
            rev=0,
            created=True,
            saved=[p for p in paths if body[p.split("/")[0]][p.split("/")[1]]],
            blank=[p for p in paths if not body[p.split("/")[0]][p.split("/")[1]]],
        )

    def _call(self, method: str, path: str, *, json: Any = None) -> Any:
        try:
            response = self._http.request(method, path, json=json)
        except httpx.TimeoutException:
            raise Unreachable(
                f"The Registry at {self.site} took too long to answer, so try again later."
            ) from None
        except httpx.TransportError:
            raise Unreachable(
                f"The Registry at {self.site} could not be reached, so check your connection "
                "and the Registry address."
            ) from None
        if response.is_success:
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                raise ServerFault(
                    "The Registry sent an answer this app cannot read, so check the Registry "
                    "address."
                ) from None
        if response.status_code == 401:
            raise TokenRefused(
                "The Registry did not accept this deposition token, because it is wrong, has ended "
                f"or was cancelled, so make a new one at {self.account_url}."
            )
        raise error_for(response, self.site)
