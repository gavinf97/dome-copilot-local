"""Saves drafts to DOME Registry v3 with a personal token.

A person makes a token (`drs_...`) on the account page of the Registry. It lasts 1 to 90 days and
can read and edit its owner's drafts, nothing else.

There is no submit here, on purpose. Decision 0002 of DOME Registry v3 says that an API token can
read and edit its owner's drafts and cannot submit, and the Registry refuses it with 403. Every
answer saved here is marked as an agent draft (`source: "agent_skill"`), and a person accepts each
one on the website before sending the entry for review. `draft_url` gives that page.

The Registry also refuses a token that tries to change an answer a person wrote or accepted.
`save_entry` leaves those answers alone and reports them, so the rest of the draft is still saved.

`save_entry` also leaves out a blank answer. In a document from `entry.build` a blank means that a
section failed, and sending it would wipe an earlier good agent draft of the same field. An answer
of "Not enough information is available" is sent word for word.

The token is never shown: not in `repr`, not in an error message, not in a log.
"""

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from .. import __version__
from ..core.fields import NULL_TEXT, PATHS, SECTIONS
from ..providers.address import is_local
from .errors import (
    BadAddress,
    BadToken,
    Conflict,
    InvalidInput,
    NotAllowed,
    NotFound,
    RateLimited,
    RegistryError,
    ServerFault,
    TokenRefused,
    Unprocessable,
    Unreachable,
)

AGENT_SOURCE = "agent_skill"
DRAFTED_SOURCES = frozenset({"copilot", "agent_skill"})

# The limits of registry-ws/src/schema-document/limits.ts, as used by entries/dto/inputs.ts.
MAX_VALUE = 20_000
MAX_QUOTE = 2_000
MAX_PAGE = 100_000
MAX_CHANGE_NOTE = 2_000
MAX_IDENTIFIER = 500
MAX_ANSWERS = len(PATHS)
MAX_TAGS = 50
MAX_TAG = 100
PUBLICATION_LIMITS = {"title": 1_000, "authors": 20_000, "doi": 300, "pmid": 30, "pmcid": 30}

# The form of a token, from registry-ws/src/accounts/tokens.service.ts.
TOKEN_FORM = re.compile(r"drs_[A-Za-z0-9_-]{43}")
# The form of an entry id that a token may use, from registry-ws/src/auth/token-scope.ts.
ID_FORM = re.compile(r"[A-Za-z0-9_-]{1,64}")
YEAR_FORM = re.compile(r"\d{4}")
# How the website tells an answer that says the paper gives nothing (registry-ui answer-text.ts).
NOTHING_FORM = re.compile(re.escape(NULL_TEXT) + r"\.?", re.IGNORECASE)

# Pages of the website, from registry-ui/src/app/app.routes.ts. `submit/:id` is the editor, where
# the person accepts drafted answers and sends the entry for review.
ACCOUNT_PAGE = "/account"
DRAFT_PAGE = "/submit/{id}"

TIMEOUT = httpx.Timeout(30.0, connect=10.0)
CONFLICT_RETRIES = 2
PERSON_WROTE = "A person wrote or accepted this answer, so it was left as it is."
# What the Registry says about each answer it refuses because a person wrote it, word for word
# from registry-ws/src/entries/draft-rules.ts. Any other message is a different refusal.
REGISTRY_PERSON_WROTE = "A person wrote or accepted this answer, so change it on the website."


@dataclass(frozen=True)
class Answer:
    """One of the 21 answers, with the quote and page that support it."""

    path: str
    value: str
    quote: str | None = None
    page: int | None = None

    @property
    def says_nothing(self) -> bool:
        """True for a blank answer, or one that says the paper gives nothing."""
        return says_nothing(self.value)

    def payload(self) -> dict[str, Any]:
        """The answer as the website sends a drafted one.

        A value that says nothing goes as it is, with no quote and no page, which is how the
        website saves a Copilot answer of "Not enough information is available". A blank value
        would go as an empty string and clear an earlier agent draft, so `save_entry` never sends
        one.
        """
        body: dict[str, Any] = {"path": self.path, "value": self.value, "source": AGENT_SOURCE}
        if self.says_nothing:
            return body
        quote = _quote(self.quote)
        if quote:
            body["quote"] = quote
        if _is_page(self.page):
            body["page"] = self.page
        return body


@dataclass
class SaveResult:
    """What `save_entry` did. `url` is the page where the person accepts the answers."""

    entry_id: str
    url: str
    rev: int
    created: bool
    saved: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    # Answers left as they are because a person wrote or accepted them: `{path, message}`.
    refused: list[dict[str, str]] = field(default_factory=list)
    # Blank answers, left out so that an earlier draft of the field stays.
    blank: list[str] = field(default_factory=list)
    # Entries already in the Registry for the same paper: `{id, title}`.
    duplicates: list[dict[str, str]] = field(default_factory=list)


def says_nothing(value: str) -> bool:
    text = value.strip() if isinstance(value, str) else ""
    return not text or NOTHING_FORM.fullmatch(text) is not None


def _is_page(page: object) -> bool:
    return isinstance(page, int) and not isinstance(page, bool) and 1 <= page <= MAX_PAGE


def _quote(quote: object) -> str:
    """The quote, cut at a word to the longest the Registry takes, so it is still in the paper."""
    if not isinstance(quote, str):
        return ""
    text = quote.strip()
    if len(text) <= MAX_QUOTE:
        return text
    cut = text[:MAX_QUOTE]
    space = cut.rfind(" ")
    return (cut[:space] if space > MAX_QUOTE // 2 else cut).rstrip()


def _same_text(a: str, b: str) -> bool:
    """As the website compares: line breaks of one kind, and no space at either end."""

    def tidy(text: str) -> str:
        return re.sub(r"\r\n?", "\n", text).strip()

    return tidy(a) == tidy(b)


def as_answer(item: "Answer | Mapping[str, Any]") -> Answer:
    if isinstance(item, Answer):
        return item
    if not isinstance(item, Mapping):
        raise InvalidInput("Each answer must have a path and a value.")
    return Answer(
        path=str(item.get("path", "")),
        value=item.get("value", ""),
        quote=item.get("quote"),
        page=item.get("page"),
    )


def check_answers(items: Iterable["Answer | Mapping[str, Any]"]) -> list[Answer]:
    """The answers, checked against the limits of the Registry before anything is sent."""
    answers = [as_answer(item) for item in items]
    unknown = [a.path for a in answers if a.path not in PATHS]
    if unknown:
        raise InvalidInput(
            f"{', '.join(unknown)} is not one of the 21 DOME fields, so check the path.", unknown
        )
    seen: set[str] = set()
    twice = []
    for answer in answers:
        if answer.path in seen:
            twice.append(answer.path)
        seen.add(answer.path)
    if twice:
        raise InvalidInput(
            f"Each answer may appear once, and {', '.join(twice)} is repeated.", twice
        )
    if len(answers) > MAX_ANSWERS:
        raise InvalidInput(f"A save can hold at most {MAX_ANSWERS} answers.")
    not_text = [a.path for a in answers if not isinstance(a.value, str)]
    if not_text:
        raise InvalidInput(f"The answer to {', '.join(not_text)} must be text.", not_text)
    long = [a.path for a in answers if len(a.value) > MAX_VALUE]
    if long:
        raise InvalidInput(
            f"The answer to {', '.join(long)} is longer than {MAX_VALUE:,} characters, "
            "so shorten it before you save.",
            long,
        )
    return answers


def answers_from_entry(
    entry: Mapping[str, Any], evidence: Mapping[str, Any] | None = None
) -> list[Answer]:
    """The 21 answers of a DOME v1.0.0 document, with quote and page from its evidence file.

    A quote whose `quoteVerified` is false in the evidence is left out with its page.
    """
    fields = (evidence or {}).get("fields")
    fields = fields if isinstance(fields, Mapping) else {}
    answers = []
    for section, names in SECTIONS.items():
        given = entry.get(section)
        given = given if isinstance(given, Mapping) else {}
        for name in names:
            path = f"{section}/{name}"
            value = given.get(name, "")
            proof = fields.get(path)
            proof = proof if isinstance(proof, Mapping) else {}
            # A quote that the evidence says was not found in the paper is not sent.
            found = proof.get("quoteVerified") is not False
            answers.append(
                Answer(
                    path=path,
                    value=value if isinstance(value, str) else "",
                    quote=proof.get("quote") if found else None,
                    page=proof.get("page") if found else None,
                )
            )
    return check_answers(answers)


def clean_publication(publication: Mapping[str, Any] | None) -> dict[str, Any]:
    """The publication fields the Registry takes, within its limits. The journal is left out
    because the Registry sets it from the identifier."""
    if not isinstance(publication, Mapping):
        return {}
    kept: dict[str, Any] = {}
    for name in ("title", "authors"):
        value = publication.get(name)
        if isinstance(value, str) and value.strip():
            kept[name] = value.strip()[: PUBLICATION_LIMITS[name]]
    year = publication.get("year")
    year = str(year).strip() if isinstance(year, (str, int)) and not isinstance(year, bool) else ""
    if YEAR_FORM.fullmatch(year):
        kept["year"] = year
    for name in ("doi", "pmid", "pmcid"):
        value = publication.get(name)
        if isinstance(value, str) and 0 < len(value.strip()) <= PUBLICATION_LIMITS[name]:
            kept[name] = value.strip()
    tags = publication.get("tags")
    if isinstance(tags, Sequence) and not isinstance(tags, str):
        texts = [t.strip() for t in tags if isinstance(t, str) and t.strip()]
        texts = [t for t in dict.fromkeys(texts) if len(t) <= MAX_TAG][:MAX_TAGS]
        if texts:
            kept["tags"] = texts
    return kept


def working_payload(
    entry: Mapping[str, Any], evidence: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """What `save_entry` would send for this document, so that a dry run shows exactly that.

    `publication` is what a new draft is made from, `answers` are as `PATCH
    /entries/:id/working` takes them, and `blank` lists the answers that are never sent. Answers
    that a person wrote or accepted are known only to the Registry, so a save may send fewer.
    Raises InvalidInput as `save_entry` does.
    """
    answers = answers_from_entry(entry, evidence)
    return {
        "publication": clean_publication(entry.get("publication")),
        "answers": [a.payload() for a in answers if a.value.strip()],
        "blank": [a.path for a in answers if not a.value.strip()],
    }


def registry_address(text: str) -> str:
    """The address of the Registry website, without a final slash or `/api`.

    https for any host. Plain http only for this computer or a private network, such as a test
    copy of the Registry run with Docker, so a token never crosses the internet unencrypted.
    """
    typed = (text or "").strip().rstrip("/")
    if typed.endswith("/api"):
        typed = typed.removesuffix("/api")
    try:
        parts = urlsplit(typed)
        _ = parts.port  # raises on a port that is not a number
    except ValueError:
        raise BadAddress(
            "This Registry address cannot be used, so check how it is typed."
        ) from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        raise BadAddress(
            "The Registry address must start with https://, such as https://registry.dome-ml.org."
        )
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise BadAddress(
            "The Registry address must be the address of the website and nothing more."
        )
    if scheme == "http" and not is_local(host):
        raise BadAddress("Plain http is only for a Registry on your own computer, so use https.")
    return f"{scheme}://{parts.netloc.lower()}{parts.path}"


def _entry_id(entry_id: object) -> str:
    text = entry_id.strip() if isinstance(entry_id, str) else ""
    if not ID_FORM.fullmatch(text):
        raise InvalidInput("This is not the id of a Registry entry, so check it.")
    return text


class _Bearer(httpx.Auth):
    """Adds the token to each request. Its repr never shows the token."""

    def __init__(self, token: str) -> None:
        self.__token = token

    def auth_flow(self, request: httpx.Request) -> Iterator[httpx.Request]:
        request.headers["Authorization"] = f"Bearer {self.__token}"
        yield request

    def __repr__(self) -> str:
        return "<token hidden>"


class RegistryClient:
    """Calls DOME Registry v3 with a personal token. Use it in a `with` block, or call `close`."""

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
        if not TOKEN_FORM.fullmatch(token):
            raise BadToken(
                "This does not look like a Registry token, which starts with drs_, so copy it "
                f"again from your account page at {self.account_url}."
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
        return f"RegistryClient(site={self.site!r}, token=<hidden>)"

    __str__ = __repr__

    def __enter__(self) -> "RegistryClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    @property
    def account_url(self) -> str:
        """Where the person makes a token, in the Personal tokens part of the account page."""
        return f"{self.site}{ACCOUNT_PAGE}#tokens"

    def draft_url(self, entry_id: str) -> str:
        """The editor page on the website, where the person accepts the answers and submits."""
        return f"{self.site}{DRAFT_PAGE.format(id=_entry_id(entry_id))}"

    # The calls. Each one is allowed for a token by registry-ws/src/auth/token-scope.ts.

    def whoami_check(self) -> int:
        """Checks the token with one cheap read. Returns how many entries the person owns."""
        page = self._call("GET", "/my/entries", params={"limit": 1})
        total = page.get("total") if isinstance(page, Mapping) else None
        return total if isinstance(total, int) else 0

    def resolve(self, identifier: str) -> dict[str, Any]:
        """The publication behind a DOI, PMID, PMCID or link, and entries that already have it."""
        return self._call("POST", "/resolve", json={"identifier": _identifier(identifier)})

    def create_draft(
        self, identifier: str | None = None, publication: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """A new draft owned by the person. The Registry sets the journal from the identifier."""
        body: dict[str, Any] = {}
        if identifier is not None:
            body["identifier"] = _identifier(identifier)
        kept = clean_publication(publication)
        if kept:
            body["publication"] = kept
        if not body:
            raise InvalidInput("Give a DOI, PMID or PMCID, or the title of the paper.")
        return self._call("POST", "/entries", json=body)

    def get_working(self, entry_id: str) -> dict[str, Any]:
        """The draft as it is now, with its `rev`. A save must send the `rev` it started from."""
        return self._call("GET", f"/entries/{_entry_id(entry_id)}/working")

    def save_answers(
        self,
        entry_id: str,
        rev: int,
        answers: Iterable[Answer | Mapping[str, Any]],
        publication: Mapping[str, Any] | None = None,
        change_note: str | None = None,
    ) -> dict[str, Any]:
        """Saves answers as agent drafts and returns the draft with its new `rev`.

        Raises Conflict when someone saved since `rev`, so read the draft again and retry. The
        Registry refuses the whole save with 422 when one answer was written by a person.
        """
        if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
            raise InvalidInput("The rev of the draft must be a whole number, so read it again.")
        body: dict[str, Any] = {
            "rev": rev,
            "answers": [a.payload() for a in check_answers(answers)],
        }
        kept = clean_publication(publication)
        if kept:
            body["publication"] = kept
        if change_note is not None:
            if not isinstance(change_note, str) or len(change_note) > MAX_CHANGE_NOTE:
                raise InvalidInput(
                    f"The change note can be at most {MAX_CHANGE_NOTE:,} characters."
                )
            body["changeNote"] = change_note
        return self._call("PATCH", f"/entries/{_entry_id(entry_id)}/working", json=body)

    # Note: no submit, unsubmit or discard. See the top of this file.

    # What save_entry would send, for a dry run.
    working_payload = staticmethod(working_payload)

    def save_entry(
        self,
        entry: Mapping[str, Any],
        evidence: Mapping[str, Any] | None = None,
        *,
        entry_id: str | None = None,
        change_note: str | None = None,
    ) -> SaveResult:
        """Saves a DOME v1.0.0 document as a draft, and returns what was saved and what was not.

        Without `entry_id` a new draft is made from the DOI, PMID or PMCID of the document, or
        from its publication when none of them is found. Answers that a person wrote or accepted
        are left as they are and listed in `refused`. When someone saves the draft at the same
        time, it is read again and the save is tried again.
        """
        answers = answers_from_entry(entry, evidence)
        if change_note is not None and len(change_note) > MAX_CHANGE_NOTE:
            raise InvalidInput(f"The change note can be at most {MAX_CHANGE_NOTE:,} characters.")
        created = entry_id is None
        working = self._start(entry) if created else self.get_working(entry_id)
        entry_id = _entry_id(working.get("id"))
        try:
            return self._fill(entry_id, working, answers, created, change_note)
        except RegistryError as error:
            # The draft exists now, so a retry with this id fills it instead of making another.
            if created:
                error.entry_id = entry_id
            raise

    def _fill(
        self,
        entry_id: str,
        working: dict[str, Any],
        answers: list[Answer],
        created: bool,
        change_note: str | None,
    ) -> SaveResult:
        result = SaveResult(
            entry_id=entry_id,
            url=self.draft_url(entry_id),
            rev=_rev(working),
            created=created,
            duplicates=_duplicates(working),
        )
        refused: dict[str, str] = {}
        conflicts = 0
        while True:
            if working.get("state") == "submitted":
                raise Conflict(
                    "This entry is with the reviewers, so take it back on the website before "
                    "you save a new draft."
                )
            send, unchanged, kept, blank = _plan(answers, working, refused)
            result.unchanged, result.blank, result.rev = unchanged, blank, _rev(working)
            result.refused = [{"path": p, "message": m} for p, m in {**kept, **refused}.items()]
            if not send:
                return result
            try:
                working = self.save_answers(entry_id, _rev(working), send, change_note=change_note)
            except Conflict:
                conflicts += 1
                if conflicts > CONFLICT_RETRIES:
                    raise
                working = self.get_working(entry_id)
                continue
            except Unprocessable as error:
                sent = {a.path for a in send}
                found = {p["path"]: p["message"] for p in error.problems}
                person = {p: m for p, m in found.items() if m.strip() == REGISTRY_PERSON_WROTE}
                # Only a refusal because a person wrote the answer is left out and tried again.
                # Anything else goes to the person as the Registry said it.
                if not found or person != found or not set(found) <= sent:
                    raise
                # The Registry saves all or nothing, so the rev is still the same.
                refused.update(found)
                continue
            result.saved = [a.path for a in send]
            result.rev = _rev(working)
            result.refused = [{"path": p, "message": m} for p, m in {**kept, **refused}.items()]
            return result

    def _start(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        publication = entry.get("publication")
        publication = publication if isinstance(publication, Mapping) else {}
        tags = clean_publication({"tags": publication.get("tags") or entry.get("tags")})
        tried = False
        for name in ("doi", "pmid", "pmcid"):
            identifier = publication.get(name)
            if not isinstance(identifier, str) or not identifier.strip():
                continue
            tried = True
            try:
                # Only the tags go with an identifier: the Registry would let a typed title
                # replace the one it found.
                return self.create_draft(identifier=identifier, publication=tags)
            except Unprocessable as error:
                if not any(p["path"] == "identifier" for p in error.problems):
                    raise
        if not clean_publication(publication).get("title"):
            if tried:
                raise InvalidInput(
                    "The Registry did not recognise the DOI, PMID or PMCID and the entry has no "
                    "title, so add the title of the paper and try again."
                )
            raise InvalidInput(
                "The entry has no title, so add the title of the paper and try again."
            )
        return self.create_draft(publication=publication)

    def _call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        try:
            response = self._http.request(method, path, json=json, params=params)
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
            if response.status_code == 204 or not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                raise ServerFault(
                    "The Registry sent an answer this app cannot read, so check the Registry "
                    "address."
                ) from None
        raise error_for(response, self.site)


def _identifier(identifier: object) -> str:
    text = identifier.strip() if isinstance(identifier, str) else ""
    if not text or len(text) > MAX_IDENTIFIER:
        raise InvalidInput("Give a DOI, PMID or PMCID of at most 500 characters.")
    return text


def _rev(working: Mapping[str, Any]) -> int:
    rev = working.get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool):
        raise ServerFault("The Registry sent a draft without its rev, so try again later.")
    return rev


def _duplicates(working: Mapping[str, Any]) -> list[dict[str, str]]:
    found = working.get("duplicates")
    if not isinstance(found, list):
        return []
    return [
        {"id": str(d.get("id", "")), "title": str(d.get("title", ""))}
        for d in found
        if isinstance(d, Mapping)
    ]


def _plan(
    answers: Sequence[Answer], working: Mapping[str, Any], refused: Mapping[str, str]
) -> tuple[list[Answer], list[str], dict[str, str], list[str]]:
    """What to send, what is already there, what a person wrote, and what is blank.

    The same rule as the website (registry-ui core/editor/draft-answers.ts): a field is filled
    when it is empty or holds a draft that nobody accepted or edited. Text a person wrote,
    edited or accepted is never replaced. A blank answer is never sent, because it means that a
    section of the run failed, and it would wipe an earlier good draft.
    """
    content = working.get("content")
    content = content if isinstance(content, Mapping) else {}
    provenance = working.get("provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    send: list[Answer] = []
    unchanged: list[str] = []
    kept: dict[str, str] = {}
    blank: list[str] = []
    for answer in answers:
        if answer.path in refused:
            continue
        if not answer.value.strip():
            blank.append(answer.path)
            continue
        section, name = answer.path.split("/")
        group = content.get(section)
        existing = group.get(name, "") if isinstance(group, Mapping) else ""
        existing = existing if isinstance(existing, str) else ""
        origin = provenance.get(answer.path)
        origin = origin if isinstance(origin, Mapping) else {}
        drafted = origin.get("source") in DRAFTED_SOURCES
        if _same_text(existing, answer.value):
            unchanged.append(answer.path)
            continue
        untouched = drafted and not origin.get("accepted") and not origin.get("edited")
        if existing.strip() and not untouched:
            kept[answer.path] = PERSON_WROTE
        else:
            send.append(answer)
    return send, unchanged, kept, blank


def error_for(response: httpx.Response, site: str) -> RegistryError:
    """The typed error for a refused call, with a plain message."""
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, Mapping) else {}
    said = body.get("message")
    if isinstance(said, list):
        said = " ".join(str(s) for s in said)
    said = said if isinstance(said, str) else ""
    if status == 401:
        return TokenRefused(
            "The Registry did not accept this token, because it is wrong or has expired, so "
            f"make a new one on your account page at {site}{ACCOUNT_PAGE}.",
            server_message=said,
        )
    if status == 403:
        return NotAllowed(
            "A token can only read and edit your own drafts, so do this on the website instead.",
            server_message=said,
        )
    if status == 404:
        return NotFound(
            "The Registry has no draft with this id that your token can open, so check the id "
            "and that the entry is yours.",
            server_message=said,
        )
    if status == 410:
        return NotFound("This entry was removed from the Registry.", server_message=said)
    if status == 409:
        current = body.get("current")
        return Conflict(
            "This draft was saved somewhere else since it was read, so reload it and try again.",
            server_message=said,
            current=current if isinstance(current, Mapping) else None,
        )
    if status in (400, 422):
        problems = body.get("problems")
        return Unprocessable(
            said or "The Registry could not use what was sent, so check the answers.",
            server_message=said,
            problems=problems if isinstance(problems, list) else (),
            status=status,
        )
    if status == 429:
        return RateLimited(
            "The Registry has had too many requests from this computer, so wait a minute and "
            "try again.",
            retry_after=_retry_after(response),
        )
    if status >= 500:
        return ServerFault(
            "The Registry had a fault, so try again in a few minutes.", server_message=said
        )
    return ServerFault(
        f"The Registry answered with status {status}, so check the Registry address.",
        server_message=said,
    )


def _retry_after(response: httpx.Response) -> float | None:
    for name, value in response.headers.items():
        if name.lower().startswith("retry-after"):
            try:
                return max(0.0, float(value))
            except ValueError:
                return None
    return None


__all__ = [
    "AGENT_SOURCE",
    "MAX_QUOTE",
    "MAX_VALUE",
    "NULL_TEXT",
    "Answer",
    "RegistryClient",
    "SaveResult",
    "answers_from_entry",
    "check_answers",
    "clean_publication",
    "registry_address",
    "says_nothing",
]
