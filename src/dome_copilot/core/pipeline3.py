"""Pipeline 3: a model with a small context reads the paper in passages, after the DOME Copilot
paper. Lifted from DOME Registry v3, where it drafts with the AI4EOSC model.

The passages are indexed with the embedding model of the provider, or by their words alone when it
has none. One call writes a card of the paper's own work, and is also the machine learning check.
Each of the 21 fields then gets its five closest passages, as in DOME Copilot v1, the card and one
call. A last call reads the card and all answers together. Every call stays within the input limit
of AI4EOSC's model, and a provider that streams, as AI4EOSC does, streams its answer.

In that last call the model only proposes, and this code decides. An answer is emptied when its
quote is not in the paper, when it names a model that the card lists as only used or cited and
not the paper's own, or when all of its content is in another answer. A trim keeps the answer's
verified quote and only words that are already in the answer or the quote. Nothing is written
from nothing.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, replace
from typing import Any

from ..providers import LostCall
from . import hostile, parse, pipeline2, prompts, prompts2, prompts3, retrieve
from .cost import estimate_tokens
from .errors import RunError
from .fields import NULL_TEXT, PATHS
from .pipeline2 import Run2
from .run import Run
from .textutil import fold

log = logging.getLogger("dome_copilot.run")

# Two at a time, so that one run never crowds the research cloud.
PARALLEL_FIELDS = 2
CARD_TOKENS = 1_500
LEAST_CARD = 500
FIELD_TOKENS = 2_000
LEAST_FIELD = 600
REVIEW_TOKENS = 4_000
LEAST_REVIEW = 1_500
# AI4EOSC's Mistral server refuses more than 11,008 tokens of input (December 2026). Every call
# is kept within this many characters, about 8,500 tokens of dense scientific text, with room for
# the markers and the title.
INPUT_CHARS = 28_000
MARGIN = 600
# The card reads the first pages and the passages closest to a few questions about the work.
CARD_FRONT = 8_000
CARD_PASSAGES = 24_000
CARD_TOP = 3
# The last call reads the start of the paper, the card and the answers, and no passages.
REVIEW_FRONT = 4_000
LEAST_REVIEW_FRONT = 2_000
# The longest answer and quote the final check reads, shortened step by step until the call fits.
REVIEW_CUTS = ((2_000, 600), (800, 300), (400, 200), (250, 120), (150, 60))
MAX_TEXT = 400
MAX_NAMES = 12
MAX_NAME = 160
MAX_DECISIONS = 2 * len(PATHS)
# Shorter content is too common to call repeated.
LEAST_REPEATED = 20
# Seconds a field waits before it asks again, when the provider is not answering.
DOWN_WAITS = (30,)
LEAST_NAME = 3
MAX_LABEL = 60


@dataclass(frozen=True)
class Card:
    """The paper's own work, as the model read it. It never reaches registry-ws."""

    is_ml: bool
    reason: str
    task: str = ""
    own_models: tuple[str, ...] = ()
    data: str = ""
    evaluation: str = ""
    used_only: tuple[tuple[str, str], ...] = ()

    def text(self) -> str:
        return json.dumps(
            {
                "task": self.task,
                "ownModels": list(self.own_models),
                "data": self.data,
                "evaluation": self.evaluation,
                "usedOrCitedOnly": [{"name": n, "use": u} for n, u in self.used_only],
            },
            ensure_ascii=False,
            indent=0,
        )


@dataclass(frozen=True)
class Decision:
    path: str
    action: str
    kind: str
    value: str
    reason: str


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[: most - 3].rstrip() + "..."


def _short(value: Any, most: int = MAX_TEXT) -> str:
    return " ".join(parse.plain(value).split())[:most]


def read_card(text: str) -> tuple[Card, dict[str, Any]]:
    """The card and the publication details proposed with it. Odd parts are left empty."""
    is_ml, reason = parse.gate(text)
    data = parse.load_object(text)
    given = data.get("ownModels")
    own = [_short(n, MAX_NAME) for n in given[:MAX_NAMES]] if isinstance(given, list) else []
    used: list[tuple[str, str]] = []
    given = data.get("usedOrCitedOnly")
    for item in given[:MAX_NAMES] if isinstance(given, list) else []:
        if isinstance(item, str):
            item = {"name": item}
        if isinstance(item, dict) and (name := _short(item.get("name"), MAX_NAME)):
            used.append((name, _short(item.get("use"), MAX_NAME)))
    card = Card(
        is_ml,
        reason,
        _short(data.get("task")),
        tuple(n for n in own if n),
        _short(data.get("data")),
        _short(data.get("evaluation")),
        tuple(used),
    )
    proposed = data.get("publication")
    return card, proposed if isinstance(proposed, dict) else {}


def read_field(text: str, path: str) -> parse.Answer:
    data = parse.load_object(text)
    inner = data.get("answers")
    source = inner if isinstance(inner, dict) else data
    item = source.get(path)
    if item is None and "value" in source:
        item = source
    if isinstance(item, str):
        item = {"value": item}
    if not isinstance(item, dict):
        raise parse.BadOutput
    return parse.answer(path, item)


def read_review(text: str) -> list[Decision]:
    """Keeps only known paths, actions and kinds. Each path is decided once."""
    data = parse.load_object(text)
    items = data.get("decisions")
    if not isinstance(items, list):
        raise parse.BadOutput
    seen: set[str] = set()
    out: list[Decision] = []
    for item in items[:MAX_DECISIONS]:
        if not isinstance(item, dict):
            continue
        path, action, kind = item.get("path"), item.get("action"), item.get("kind")
        if (
            path not in PATHS
            or path in seen
            or action not in prompts3.ACTIONS
            or kind not in prompts3.KINDS
        ):
            continue
        seen.add(path)
        if action != "keep":
            reason = _short(item.get("reason"), pipeline2.MAX_REASON)
            out.append(Decision(path, action, kind, parse.plain(item.get("value")), reason))
    return out


def _names(names: Any) -> list[str]:
    folded = (fold(n).lower() for n in names)
    return [n for n in folded if len(n) >= LEAST_NAME]


def covers_one(part: str, answers: list[parse.Answer]) -> bool:
    """True when a folded line is in one of the answers or quotes."""
    return any(
        part in fold(a.value).lower() or part in fold(a.quote or "").lower() for a in answers
    )


def _content(value: str) -> str:
    """The value without its labels, folded, so that the same content can be compared."""
    out = []
    for line in value.split("\n"):
        line = line.strip().removeprefix("- ").strip()
        head, colon, rest = line.partition(": ")
        if colon and len(head) <= MAX_LABEL and "//" not in head:
            line = rest
        out.append(fold(line).lower())
    return "".join(out)


class Run3(Run2):
    """Passages, a card, one call a field, and a last call over all the answers."""

    version = prompts3.PROMPT_VERSION

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._card = Card(False, "")
        self._card_vectors: list[list[float]] | None = None
        self._by_meaning = False
        self._gave_up = False

    async def _index(self) -> None:
        await self._stage("indexing", "Finding the passages of the paper.")
        self._passages = retrieve.Index(self._documents, numbered=self._has_pages)
        if not getattr(self._job.caller, "embed_model", None):
            # The provider has no embedding model, so the passages are found by their words.
            return
        texts = [self._passages.text(p) for p in self._passages.passages]
        questions = [prompts3.query(q) for q in prompts3.CARD_QUERIES]
        vectors = await self._embed(texts + questions)
        if vectors is not None:
            self._passages.add_vectors(vectors[: len(texts)])
            self._card_vectors = vectors[len(texts) :]
            self._by_meaning = True

    async def _embed(self, texts: list[str]) -> list[list[float]] | None:
        """The vectors, or None when the embedding model failed and words alone must do."""
        job = self._job
        _, held = job.ledger.hold(sum(estimate_tokens(t) for t in texts), 0, 0)
        try:
            found = await job.caller.embed(texts)
        except LostCall as lost:
            job.ledger.lost(held)
            await self._usage()
            error = lost.error
        except RunError as refused:
            job.ledger.release(held)
            error = refused
        except asyncio.CancelledError:
            job.ledger.lost(held)
            raise
        else:
            job.ledger.settle(held, found.tokens, 0, 0)
            await self._usage()
            return found.vectors
        if error.code not in ("internal", "provider_down"):
            raise error
        log.info("embedding failed with %s", error.code)
        note = "The passages were found by their words alone, because the embedding model "
        note += "did not answer."
        await self._error(RunError(error.code, note), fatal=False)
        self._by_meaning = False
        return None

    def _front(self, most: int) -> str:
        """The first pages of the paper, up to `most` characters, with their markers."""
        lines, size = ["[Document 0: the paper]"], 0
        for number, page in enumerate(self._documents[0] if self._documents else [], 1):
            if size >= most:
                break
            if self._has_pages:
                lines.append(f"[Page {number}]")
            lines.append(page[: most - size])
            size += len(page)
        return "\n".join(lines)

    def _card_paper(self) -> str:
        vectors = self._card_vectors or [None] * len(prompts3.CARD_QUERIES)
        found = [
            passage
            for question, vector in zip(prompts3.CARD_QUERIES, vectors, strict=True)
            for passage in self._passages.search(question, vector, CARD_TOP)
        ]
        room = self._room(
            prompts3.card_task(self._job.publication), prompts3.card_schema(self._job.publication)
        )
        front = self._front(min(CARD_FRONT, room * 2 // 5))
        rest = max(0, min(CARD_PASSAGES, room - len(front) - 2))
        text = f"{front}\n\n{self._passages.render(retrieve.merge(found), rest)}"
        return prompts3.passages_block(text, self._title)

    def _room(self, task: str, schema: dict[str, Any]) -> int:
        """The characters of paper that one call can hold with this task and schema."""
        fixed = len(self._system) + len(task) + len(json.dumps(schema, separators=(",", ":")))
        return max(2_000, INPUT_CHARS - fixed - MARGIN - len(prompts.RETRY_LINE))

    async def _ask_gate(self) -> tuple[bool, str]:
        publication = self._job.publication
        card, proposed = await self._ask_json(
            prompts3.card_task(publication),
            prompts3.card_schema(publication),
            CARD_TOKENS,
            LEAST_CARD,
            read_card,
            self._card_paper(),
        )
        self._card = self._safe(card)
        if publication:
            await self._publish(proposed)
        return card.is_ml, card.reason

    def _safe(self, card: Card) -> Card:
        """The card goes into every later call, so nothing in it may give orders or links."""

        def keep(text: str) -> str:
            return "" if self._guard.refuses(text, None) else self._guard.links(text)

        return Card(
            card.is_ml,
            card.reason,
            keep(card.task),
            tuple(n for n in map(keep, card.own_models) if n),
            keep(card.data),
            keep(card.evaluation),
            tuple((keep(n), keep(u)) for n, u in card.used_only if keep(n)),
        )

    async def _draft(self) -> None:
        try:
            await self._draft_fields()
        except RunError:
            # What was drafted before the fault is still of use.
            await self._send_all([])
            raise
        self._blank_same_text()
        reviews = await self._review()
        await self._send_all(reviews)

    def _query(self, path: str) -> str:
        own = "; ".join(self._card.own_models)
        query = prompts3.field_query(path)
        return f"{query} The paper's own model: {own}" if own else query

    async def _draft_fields(self) -> None:
        queries = [self._query(p) for p in PATHS]
        vectors: list[list[float] | None] = [None] * len(PATHS)
        if self._by_meaning:
            found = await self._embed([prompts3.query(q) for q in queries])
            vectors = list(found) if found is not None else vectors
        slots = asyncio.Semaphore(PARALLEL_FIELDS)
        failed: list[RunError] = []
        first: RunError | None = None
        try:
            async with asyncio.TaskGroup() as group:
                for path, query, vector in zip(PATHS, queries, vectors, strict=True):
                    group.create_task(self._field(path, query, vector, slots, failed))
        except* RunError as faults:
            first = next(e for e in faults.exceptions if isinstance(e, RunError))
        if first is not None:
            raise first
        if failed:
            fields = "field has" if len(failed) == 1 else "fields have"
            note = f"{len(failed)} {fields} no draft. {failed[0].message}"
            await self._error(RunError(failed[0].code, note), fatal=False)

    async def _field(
        self,
        path: str,
        query: str,
        vector: list[float] | None,
        slots: asyncio.Semaphore,
        failed: list[RunError],
    ) -> None:
        async with slots:
            if self._gave_up:
                # The provider stopped answering: no more calls, the drafts so far are kept.
                self._handled += 1
                failed.append(RunError("provider_down", "The provider stopped answering."))
                await self._progress()
                return
            found = self._passages.search(query, vector)
            task, schema = prompts3.field_task(path, self._card.text()), prompts3.field_schema(path)
            room = self._room(task, schema)
            paper = prompts3.passages_block(self._passages.render(found, room), self._title)
            for wait in (*DOWN_WAITS, None):
                try:
                    answer = await self._ask_json(
                        task,
                        schema,
                        FIELD_TOKENS,
                        LEAST_FIELD,
                        lambda text: read_field(text, path),
                        paper,
                    )
                except RunError as error:
                    # The research cloud drops calls for a minute or two at times. One field
                    # waits and asks again, and then is left without a draft, not the whole run.
                    if error.code == "provider_down" and wait is not None:
                        await asyncio.sleep(wait)
                        continue
                    if error.code not in ("internal", "cost_cap", "provider_down"):
                        raise
                    self._gave_up = self._gave_up or error.code == "provider_down"
                    failed.append(error)
                else:
                    self._drafts[path] = await self._checked(answer)
                break
        self._handled += 1
        await self._progress()

    def _blank_same_text(self) -> None:
        """The same long text in several fields is a sign of a paper that gives orders."""
        values = [a.value for a in self._drafts.values() if a.value != NULL_TEXT]
        if not hostile.one_text_everywhere(values):
            return
        groups: dict[str, list[str]] = {}
        for value in values:
            groups.setdefault(fold(value).lower(), []).append(value)
        for path, answer in list(self._drafts.items()):
            same = groups.get(fold(answer.value).lower(), [])
            # The same rule for each text as for all: a short one counts from more fields.
            if answer.value != NULL_TEXT and hostile.one_text_everywhere(same):
                self._drafts[path] = parse.Answer(path, NULL_TEXT, None, None, 0)
        log.info("the same text in several fields was made blank")

    async def _review(self) -> list[dict[str, Any]]:
        """Changes the drafts and returns what the person is told."""
        if self._gave_up:
            return []
        rows = [
            {
                "path": a.path,
                "value": a.value,
                "quote": a.quote or "",
                "quoteFound": self._find(a) is not None,
            }
            for a in (self._drafts[p] for p in PATHS if p in self._drafts)
            if a.value != NULL_TEXT
        ]
        if not rows:
            return []
        await self._stage("reviewing", "Checking the answers against each other.")
        task, room = self._review_call(rows)
        try:
            decisions = await self._ask_json(
                task,
                prompts3.review_schema(),
                REVIEW_TOKENS,
                LEAST_REVIEW,
                read_review,
                prompts3.passages_block(self._front(min(REVIEW_FRONT, room)), self._title),
            )
        except RunError as error:
            note = f"The final check was not made. {error.message}"
            await self._error(RunError(error.code, note), fatal=False)
            return []
        # Repairs may only use the answers as they were before the check changed any of them.
        self._before = dict(self._drafts)
        return [said for decision in decisions if (said := self._decide(decision))]

    def _review_call(self, rows: list[dict[str, Any]]) -> tuple[str, int]:
        """The task of the final check and the room left for the start of the paper.

        Long answers and quotes are shortened in what the check reads until the call fits. The
        answers themselves are not changed here.
        """
        schema = prompts3.review_schema()
        task, room = "", 0
        for value, quote in REVIEW_CUTS:
            shown = [
                {**row, "value": _cut(row["value"], value), "quote": _cut(row["quote"], quote)}
                for row in rows
            ]
            task = prompts3.review_task(self._card.text(), shown)
            room = self._room(task, schema)
            if room >= LEAST_REVIEW_FRONT:
                break
        return task, room

    def _decide(self, decision: Decision) -> dict[str, Any] | None:
        """Uses the decision or not. None when there was no answer to decide on.

        Code agrees before an answer is emptied or repaired. Otherwise a note of low confidence is
        added to its text, and the answer itself is kept as it is.
        """
        path = decision.path
        old = self._drafts.get(path)
        if old is None or old.value == NULL_TEXT:
            return None
        found = self._find(old) is not None
        repaired = self._repaired(old, decision.value) if decision.action == "repair" else None
        empty = decision.action == "clear" and (
            (decision.kind == "other_model" and self._about_other(old))
            or (decision.kind in ("wrong", "unsupported") and not found)
            or (decision.kind in ("repeated", "wrong_field") and self._repeated(old))
        )
        if empty:
            self._drafts[path] = parse.Answer(path, NULL_TEXT, None, None, 0)
        elif repaired is not None:
            self._drafts[path] = repaired
        else:
            self._drafts[path] = replace(old, value=f"{old.value}\n{self._note(decision)}")
        return self._told(decision.kind, (path,), decision.reason, True)

    def _evidence(self) -> list[parse.Answer]:
        return [a for a in self._before.values() if a.value != NULL_TEXT]

    def _repeated(self, answer: parse.Answer) -> bool:
        """True when all the content of the answer is in another answer too."""
        mine = _content(answer.value)
        if len(mine) < LEAST_REPEATED:
            return False
        return any(
            mine in _content(other.value) for other in self._evidence() if other.path != answer.path
        )

    def _repaired(self, old: parse.Answer, value: str) -> parse.Answer | None:
        """The repaired answer, made only of lines that are in the answers or their quotes."""
        if not value or parse.says_nothing(value) or value.strip() == old.value.strip():
            return None
        parts = [fold(line.strip().removeprefix("- ")).lower() for line in value.split("\n")]
        parts = [p for p in parts if p]
        if not parts:
            return None

        def covers(answer: parse.Answer) -> bool:
            have = (fold(answer.value).lower(), fold(answer.quote or "").lower())
            return all(any(p in text for text in have) for p in parts)

        if not all(covers_one(p, self._evidence()) for p in parts):
            return None
        if self._guard.refuses(value, old.quote):
            return None
        # The quote of the answer that holds all of it, its own first. With none, no quote.
        source = next(
            (a for a in [old, *self._evidence()] if a.quote and covers(a) and self._find(a)),
            None,
        )
        text = self._guard.links(value.strip())
        if source is None:
            return parse.Answer(old.path, text, None, None, 0)
        return parse.Answer(old.path, text, *parse.place_of(source))

    def _note(self, decision: Decision) -> str:
        reason = " ".join(decision.reason.split())
        copied = fold(reason).lower() == fold(prompts2.EXAMPLE_REASON).lower()
        if not reason or copied or self._guard.refuses(reason, None):
            reason = "Check this answer against the paper."
        return f"(Low confidence: {self._guard.links(reason)})"

    def _about_other(self, answer: parse.Answer) -> bool:
        """True when the answer names a model the paper only uses or cites, and not its own."""
        said = fold(f"{answer.value} {answer.quote or ''}").lower()
        value = fold(answer.value).lower()
        others = _names(n for n, _ in self._card.used_only)
        own = _names(self._card.own_models)
        return any(n in said for n in others) and not any(n in value for n in own)


def make(job: Any, emit: Any, pipeline: str) -> Run:
    # The details have their own words and read the whole paper in every pipeline.
    if pipeline == "3" and job.task != "details":
        return Run3(job, emit)
    return pipeline2.make(job, emit, pipeline)


def prompt_version(pipeline: str) -> str:
    return prompts3.PROMPT_VERSION if pipeline == "3" else pipeline2.prompt_version(pipeline)
