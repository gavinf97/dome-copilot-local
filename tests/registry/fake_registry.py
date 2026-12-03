"""A small stand-in for the parts of DOME Registry v3 that a token may call.

It follows registry-ws: the token scope of auth/token-scope.ts, the limits of entries/dto/inputs.ts
(unknown keys give 400, as with `forbidNonWhitelisted`), a 409 with `current` on a stale rev, and
the token rule of entries/draft-rules.ts, under which a save that would change a person's answer
is refused whole with 422 and `problems`.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from dome_copilot.core.fields import PATHS, SECTIONS

TOKEN = "drs_" + "A" * 43
OTHER_TOKEN = "drs_" + "B" * 43

_ID = "[A-Za-z0-9_-]{1,64}"
# Copied from registry-ws/src/auth/token-scope.ts.
ALLOWED: list[tuple[str, re.Pattern[str]]] = [
    ("GET", re.compile(rf"^/api/entries(/{_ID}(/(working|schema\.json|trail|compare))?)?/?$")),
    ("GET", re.compile(rf"^/api/entries/{_ID}/versions/\d{{1,6}}/?$")),
    ("GET", re.compile(r"^/api/my/entries/?$")),
    ("GET", re.compile(rf"^/api/journals(/{_ID})?/?$")),
    ("GET", re.compile(r"^/api/(stats|health|health/ready)/?$")),
    ("POST", re.compile(r"^/api/resolve/?$")),
    ("POST", re.compile(r"^/api/entries/?$")),
    ("PATCH", re.compile(rf"^/api/entries/{_ID}/working/?$")),
]

ANSWER_KEYS = {"path", "value", "source", "accepted", "runId", "quote", "page", "proof"}
PUBLICATION_KEYS = {"title", "authors", "journal", "year", "doi", "pmid", "pmcid", "tags"}
PAPERS = {
    "10.1000/known": {
        "title": "A known paper",
        "authors": "Ada Lovelace",
        "journal": "Journal of Tests",
        "year": "2024",
        "doi": "10.1000/known",
        "pmid": "",
        "pmcid": "",
        "tags": [],
    },
    "PMC123": {
        "title": "An open paper",
        "authors": "Alan Turing",
        "journal": "Journal of Tests",
        "year": "2023",
        "doi": "",
        "pmid": "",
        "pmcid": "PMC123",
        "tags": [],
    },
}
PERSON_WROTE = "A person wrote or accepted this answer, so change it on the website."


def empty_content() -> dict[str, dict[str, str]]:
    return {s: dict.fromkeys(names, "") for s, names in SECTIONS.items()}


@dataclass
class Entry:
    id: str
    owner: str
    publication: dict[str, Any]
    rev: int = 1
    state: str = "draft"
    content: dict[str, dict[str, str]] = field(default_factory=empty_content)
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    duplicates: list[dict[str, str]] = field(default_factory=list)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rev": self.rev,
            "state": self.state,
            "publication": self.publication,
            "content": self.content,
            "provenance": self.provenance,
            "duplicates": self.duplicates,
            "problems": [],
            "can": {"entry.edit": True},
        }

    def person_writes(self, path: str, value: str) -> None:
        """A person typed this answer on the website."""
        section, name = path.split("/")
        self.content[section][name] = value
        self.provenance[path] = {"source": "manual", "accepted": True}
        self.rev += 1


def _bad(status: int, message: Any, **extra: Any) -> httpx.Response:
    names = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found"}
    body = {"statusCode": status, "message": message, **extra}
    if status in names:
        body["error"] = names[status]
    return httpx.Response(status, json=body)


class FakeRegistry:
    """Use `transport` with the client. `calls` records every request that reached it."""

    def __init__(self) -> None:
        self.entries: dict[str, Entry] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.queued: list[httpx.Response] = []
        # Saves by someone else that land just before the next PATCH arrives.
        self.saves_elsewhere = 0
        # Called with the entry just before a PATCH is handled, as if a person acted then.
        self.before_patch: Callable[[Entry], None] | None = None
        self.tokens = {TOKEN: "me", OTHER_TOKEN: "someone else"}
        self.transport = httpx.MockTransport(self.handle)

    def add(self, entry_id: str, owner: str = "me", **publication: Any) -> Entry:
        entry = Entry(entry_id, owner, {"title": "A paper", **publication})
        self.entries[entry_id] = entry
        return entry

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        if self.queued:
            return self.queued.pop(0)
        bearer = request.headers.get("authorization", "")
        account = self.tokens.get(bearer.removeprefix("Bearer "))
        if not bearer.startswith("Bearer ") or account is None:
            return _bad(401, "This API token is not valid, so make a new one in your account.")
        path = request.url.path
        if not any(m == request.method and r.match(path) for m, r in ALLOWED):
            return _bad(403, "An API token can only read and edit your own drafts.")
        return self.route(request.method, path, body, account, request)

    def route(
        self, method: str, path: str, body: Any, account: str, request: httpx.Request
    ) -> httpx.Response:
        if method == "GET" and path == "/api/my/entries":
            mine = [e for e in self.entries.values() if e.owner == account]
            return httpx.Response(
                200, json={"items": [], "total": len(mine), "skip": 0, "limit": 1}
            )
        if method == "POST" and path == "/api/resolve":
            found = PAPERS.get(body.get("identifier", ""))
            if not found:
                return _bad(422, "We found no paper.", problems=[{"path": "identifier"}])
            # Like the Registry, the entries already made for the same paper.
            same = [
                {"id": e.id, "title": str(e.publication.get("title", ""))}
                for e in self.entries.values()
                if found.get("doi") and e.publication.get("doi") == found.get("doi")
            ]
            return httpx.Response(200, json={"publication": found, "duplicates": same})
        if method == "POST" and path == "/api/entries":
            return self.create(body, account)
        entry_id = path.split("/")[3]
        entry = self.entries.get(entry_id)
        if entry is None or entry.owner != account:
            return _bad(404, "This entry was not found.")
        if method == "GET":
            return httpx.Response(200, json=entry.view())
        return self.save(entry, body)

    def create(self, body: dict[str, Any], account: str) -> httpx.Response:
        if set(body) - {"identifier", "publication"}:
            return _bad(400, ["property should not exist"])
        typed = body.get("publication") or {}
        if set(typed) - PUBLICATION_KEYS:
            return _bad(400, ["property should not exist"])
        identifier = body.get("identifier")
        if identifier:
            found = PAPERS.get(identifier)
            if not found:
                return _bad(
                    422,
                    "We found no paper for this identifier, so check it or enter the details "
                    "yourself.",
                    problems=[{"path": "identifier", "message": "No paper was found."}],
                )
            publication = {**found, **{k: typed[k] for k in ("tags",) if k in typed}}
        else:
            publication = typed
        entry = self.add(f"e{len(self.entries) + 1}", account, **publication)
        if identifier == "10.1000/known":
            entry.duplicates = [{"id": "old1", "title": "A known paper"}]
        return httpx.Response(201, json=entry.view())

    def save(self, entry: Entry, body: dict[str, Any]) -> httpx.Response:
        for _ in range(self.saves_elsewhere):
            entry.rev += 1
        self.saves_elsewhere = 0
        if self.before_patch:
            self.before_patch(entry)
        problem = self.shape_problem(body)
        if problem:
            return _bad(400, [problem])
        if body["rev"] != entry.rev:
            return httpx.Response(
                409,
                json={
                    "statusCode": 409,
                    "message": "Someone saved this entry first.",
                    "current": {"rev": entry.rev, "updatedByName": "A registered user"},
                },
            )
        if entry.state == "submitted":
            return httpx.Response(409, json={"statusCode": 409, "message": "With reviewers."})
        problems = []
        changes = []
        for answer in body.get("answers", []):
            path, value = answer["path"], answer["value"].strip()
            section, name = path.split("/")
            before = entry.content[section][name]
            previous = entry.provenance.get(path)
            if value == before:
                continue
            drafted = previous and previous["source"] in ("copilot", "agent_skill")
            if before and not (drafted and not previous.get("accepted")):
                problems.append({"path": path, "message": PERSON_WROTE})
                continue
            changes.append((section, name, path, value, answer))
        if problems:
            return httpx.Response(
                422,
                json={
                    "statusCode": 422,
                    "message": "Some answers could not be saved.",
                    "problems": problems,
                },
            )
        for section, name, path, value, answer in changes:
            entry.content[section][name] = value
            if value:
                kept = {k: answer[k] for k in ("quote", "page") if k in answer}
                entry.provenance[path] = {"source": "agent_skill", "accepted": False, **kept}
            else:
                entry.provenance.pop(path, None)
        if changes:
            entry.rev += 1
        return httpx.Response(200, json=entry.view())

    @staticmethod
    def shape_problem(body: dict[str, Any]) -> str:
        if set(body) - {"rev", "publication", "answers", "details", "changeNote"}:
            return "property should not exist"
        if not isinstance(body.get("rev"), int) or body["rev"] < 0:
            return "rev must be an integer"
        answers = body.get("answers", [])
        if len(answers) > 21:
            return "answers must contain no more than 21 elements"
        if len({a.get("path") for a in answers}) != len(answers):
            return "Each answer may appear once."
        for a in answers:
            if set(a) - ANSWER_KEYS:
                return "property should not exist"
            if a.get("path") not in PATHS:
                return "path must be one of the following values"
            if not isinstance(a.get("value"), str) or len(a["value"]) > 20_000:
                return "value must be shorter than or equal to 20000 characters"
            if a.get("source") not in (None, "manual", "copilot", "agent_skill"):
                return "source must be one of the following values"
            if "quote" in a and (not isinstance(a["quote"], str) or len(a["quote"]) > 2000):
                return "quote must be shorter than or equal to 2000 characters"
            page = a.get("page")
            if page is not None and (not isinstance(page, int) or not 1 <= page <= 100_000):
                return "page must not be less than 1"
        note = body.get("changeNote")
        if note is not None and len(note) > 2000:
            return "changeNote must be shorter than or equal to 2000 characters"
        return ""
