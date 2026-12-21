"""The large model mode: draft from the whole paper, then check all answers together.

The model proposes changes and this code decides. A change is used only when its quote is in the
paper, or when it empties an answer whose own quote is not. Anything else becomes a note to the
person. When the check fails the drafts are sent as they are, so it can never cost an answer.
"""

import logging
from dataclasses import dataclass
from typing import Any

from . import hostile, modes, parse, promptfiles, prompts_large, publication
from .cost import now_utc
from .errors import RunError
from .fields import NULL_TEXT, PATHS, SECTIONS
from .run import GATE_TOKENS, LEAST_GATE, Run
from .textutil import fold

log = logging.getLogger("dome_copilot.run")

_SETTINGS = promptfiles.settings("large")
ALL_TOKENS = _SETTINGS["all_tokens"]
LEAST_ALL = _SETTINGS["least_all"]
REVIEW_TOKENS = _SETTINGS["review_tokens"]
LEAST_REVIEW = _SETTINGS["least_review"]
MAX_CHANGES = _SETTINGS["max_changes"]
MAX_NOTES = _SETTINGS["max_notes"]
MAX_REASON = _SETTINGS["max_reason"]


@dataclass(frozen=True)
class Change:
    answer: parse.Answer
    kind: str
    reason: str


@dataclass(frozen=True)
class Note:
    paths: tuple[str, ...]
    kind: str
    reason: str


def read_review(text: str) -> tuple[list[Change], list[Note]]:
    """Keeps only known paths and kinds. Each path may change once."""
    data = parse.load_object(text)
    if not isinstance(data.get("changes"), list) and not isinstance(data.get("notes"), list):
        raise parse.BadOutput
    changes: dict[str, Change] = {}
    for item in _items(data.get("changes"), 2 * MAX_CHANGES):
        path, kind = item.get("path"), item.get("kind")
        if path not in PATHS or kind not in prompts_large.KINDS or path in changes:
            continue
        answer = parse.answer(path, item)
        changes[path] = Change(answer, kind, _reason(item))
    notes: list[Note] = []
    for item in _items(data.get("notes"), 2 * MAX_NOTES):
        given = item.get("paths")
        paths = [p for p in given if p in PATHS] if isinstance(given, list) else []
        paths = tuple(dict.fromkeys(paths))
        if paths and item.get("kind") in prompts_large.NOTE_KINDS and len(notes) < MAX_NOTES:
            notes.append(Note(paths, item["kind"], _reason(item)))
    return list(changes.values()), notes


def read_gate(text: str) -> tuple[bool, str, dict[str, Any]]:
    answer, reason = parse.gate(text)
    given = parse.load_object(text).get("publication")
    return answer, reason, given if isinstance(given, dict) else {}


def _items(value: Any, most: int) -> list[dict[str, Any]]:
    rows = value[:most] if isinstance(value, list) else []
    return [row for row in rows if isinstance(row, dict)]


def _reason(item: dict[str, Any]) -> str:
    return " ".join(parse.plain(item.get("reason")).split())[:MAX_REASON]


class Run2(Run):
    """All 21 answers in one call, or one call a section when that fails."""

    MODE = modes.LARGE.id
    STRICT_GATE = promptfiles.settings(MODE)["strict_check"]

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._drafts: dict[str, parse.Answer] = {}

    async def _ask_gate(self) -> tuple[bool, str]:
        if not self._job.publication:
            return await super()._ask_gate()
        answer, reason, proposed = await self._ask_json(
            prompts_large.gate_task(self.STRICT_GATE),
            prompts_large.gate_schema(),
            GATE_TOKENS,
            LEAST_GATE,
            read_gate,
            self._start_of_paper(),
        )
        await self._publish(proposed)
        return answer, reason

    async def _publish(self, proposed: dict[str, Any]) -> None:
        """Only what is printed word for word on the first pages is sent."""
        found = publication.check(
            proposed, self._documents, pages=self._has_pages, newest_year=now_utc().year
        )
        for item in found:
            if not self._guard.refuses(item["value"], item["value"]):
                await self._emit({"type": "publication", **item})

    async def _draft(self) -> None:
        try:
            if not await self._draft_whole():
                await super()._draft()
        except RunError:
            # What was drafted before the fault is still of use.
            await self._send_all([])
            raise
        reviews = await self._review()
        await self._send_all(reviews)

    async def _draft_whole(self) -> bool:
        """False when the one big reply was not usable. Then the sections are asked for."""
        short = self._job.ledger.priced and not self._job.thinking
        try:
            answers = await self._ask_json(
                prompts_large.draft_all_task(),
                prompts_large.draft_all_schema(),
                ALL_TOKENS if short else ALL_TOKENS * 2,
                LEAST_ALL,
                self._read_all,
            )
        except RunError as error:
            if error.code not in ("internal", "cost_cap"):
                raise
            log.info("whole draft not usable")
            return False
        for answer in answers:
            self._drafts[answer.path] = await self._checked(answer)
        self._handled = len(PATHS)
        await self._progress()
        return True

    @classmethod
    def _read_all(cls, text: str) -> list[parse.Answer]:
        answers = [a for name in SECTIONS for a in parse.section(text, name)]
        if hostile.one_text_everywhere([a.value for a in answers if a.value != NULL_TEXT]):
            raise parse.BadOutput
        return answers

    def _section_prompt(self, name: str) -> str:
        return prompts_large.section_task(name)

    async def _keep(self, answer: parse.Answer) -> None:
        self._drafts[answer.path] = answer
        self._handled += 1

    async def _review(self) -> list[dict[str, Any]]:
        """Changes the drafts and returns what the person is told."""
        if not self._drafts:
            return []
        await self._stage("reviewing", "Checking the answers against each other.")
        rows = [
            {
                "path": a.path,
                "value": a.value,
                "quote": a.quote or "",
                "quoteFound": a.value == NULL_TEXT or self._find(a) is not None,
            }
            for a in (self._drafts[p] for p in PATHS if p in self._drafts)
        ]
        short = self._job.ledger.priced and not self._job.thinking
        try:
            changes, notes = await self._ask_json(
                prompts_large.review_task(rows),
                prompts_large.review_schema(),
                REVIEW_TOKENS if short else REVIEW_TOKENS * 3,
                LEAST_REVIEW,
                read_review,
            )
        except RunError as error:
            note = f"The final check was not made. {error.message}"
            await self._error(RunError(error.code, note), fatal=False)
            return []
        told = [said for change in changes if (said := self._apply(change))]
        # An answer that changed is not the one that a note was about.
        changed = {r["paths"][0] for r in told if r["changed"]}
        told += [
            self._told(n.kind, n.paths, n.reason, False)
            for n in notes
            if not changed & set(n.paths)
        ]
        return told

    def _apply(self, change: Change) -> dict[str, Any] | None:
        """Uses the change or not. None when the person need not hear of it."""
        new, path = change.answer, change.answer.path
        old = self._drafts.get(path) or parse.Answer(path, NULL_TEXT, None, None, 0)
        if fold(new.value) == fold(old.value):
            # The same words. Only a quote that could not be found is worth another.
            mends = self._find(old) is None and self._find(new) is not None
            if mends and not self._guard.refuses(new.value, new.quote):
                self._drafts[path] = parse.Answer(path, old.value, *parse.place_of(new))
            return None
        if new.value == NULL_TEXT:
            use = old.value != NULL_TEXT and self._find(old) is None
        else:
            new = parse.with_value(new, self._guard.links(new.value))
            use = self._find(new) is not None and not self._guard.refuses(new.value, new.quote)
        if use:
            self._drafts[path] = new
        return self._told(change.kind, (path,), change.reason, use)

    def _told(
        self, kind: str, paths: tuple[str, ...], reason: str, changed: bool
    ) -> dict[str, Any]:
        reason = hostile.LINK.sub(hostile.LINK_MARK, reason)
        copied = fold(reason).lower() == fold(prompts_large.EXAMPLE_REASON).lower()
        if copied or self._guard.refuses(reason, None):
            reason = ""
        return {
            "type": "review",
            "kind": kind,
            "paths": list(paths),
            "reason": reason,
            "changed": changed,
        }

    async def _send_all(self, told: list[dict[str, Any]]) -> None:
        for path in PATHS:
            if path in self._drafts:
                await self._send(self._drafts[path])
        for item in told:
            await self._emit(item)


def make(job: Any, emit: Any, mode: str) -> Run:
    """The run of a mode, named by its id or its old number."""
    # The details have their own words and nothing to compare.
    if modes.of(mode) is modes.SMALL or job.task == "details":
        return Run(job, emit)
    return Run2(job, emit)
