"""The short context mode: a model with a small context reads the paper in passages, after the
DOME Copilot paper. Lifted from DOME Registry v3, where it drafts with the AI4EOSC model.

The passages are indexed with the embedding model of the provider, or by their words alone when it
has none. One call writes a card of the paper's own work, and is also the machine learning check.
Each of the 21 fields then gets the closest passages that fit, best first, as in DOME Copilot v1,
the card and one call. Every call stays within the input limit of AI4EOSC's model, and a provider
that streams, as AI4EOSC does, streams its answer.

There is no final check over all the answers. On this model it emptied right answers and added
notes that said nothing (study of December 2026), so its words are kept for later only.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from ..providers import LostCall
from . import (
    hostile,
    mode_large,
    modes,
    parse,
    promptfiles,
    prompts,
    prompts_short_context,
    retrieve,
)
from .cost import estimate_tokens
from .errors import RunError
from .fields import NULL_TEXT, PATHS
from .mode_large import Run2
from .run import RUN_SECONDS, Run
from .textutil import fold

log = logging.getLogger("dome_copilot.run")

_SETTINGS = promptfiles.settings("short-context")
# The most passages a field reads, taken best first while they fit in the call.
FIELD_MOST = _SETTINGS["field_most"]
# Two at a time, so that one run never crowds the research cloud.
PARALLEL_FIELDS = _SETTINGS["parallel_fields"]
CARD_TOKENS = _SETTINGS["card_tokens"]
LEAST_CARD = _SETTINGS["least_card"]
FIELD_TOKENS = _SETTINGS["field_tokens"]
LEAST_FIELD = _SETTINGS["least_field"]
# AI4EOSC's Mistral server refuses more than 11,008 tokens of input (December 2026). Every call
# is kept within this many characters, about 8,500 tokens of dense scientific text, with room for
# the markers and the title.
INPUT_CHARS = _SETTINGS["input_chars"]
MARGIN = _SETTINGS["margin"]
# The card reads the first pages and the passages closest to a few questions about the work.
CARD_FRONT = _SETTINGS["card_front"]
CARD_PASSAGES = _SETTINGS["card_passages"]
CARD_TOP = _SETTINGS["card_top"]
MAX_TEXT = _SETTINGS["max_text"]
MAX_NAMES = _SETTINGS["max_names"]
MAX_NAME = _SETTINGS["max_name"]
# Seconds a field waits before it asks again, when the provider is not answering.
DOWN_WAITS = tuple(_SETTINGS["down_waits"])
# Fields in a row that the provider did not answer before the run stops asking.
DOWN_FIELDS = _SETTINGS["down_fields"]
# Seconds before the end of the run's time when no new field is asked for, so that the drafts so
# far are sent before the run is stopped. The longest wait and one slow call fit in it.
LATE_MARGIN = _SETTINGS["late_margin"]
LATE = "The run was near its time limit, so Copilot stopped asking."
LEAST_NAME = _SETTINGS["least_name"]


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


class Run3(Run2):
    """Passages, a card and one call a field. No final check."""

    MODE = modes.SHORT_CONTEXT.id
    # The stricter machine learning check turned away real papers on a small model.
    STRICT_GATE = promptfiles.settings(MODE)["strict_check"]

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._card = Card(False, "")
        self._card_vectors: list[list[float]] | None = None
        self._by_meaning = False
        self._gave_up = False
        self._down_in_a_row = 0
        self._started = time.monotonic()

    async def _index(self) -> None:
        await self._stage("indexing", "Finding the passages of the paper.")
        self._passages = retrieve.Index(self._documents, numbered=self._has_pages)
        if not getattr(self._job.caller, "embed_model", None):
            # The provider has no embedding model, so the passages are found by their words.
            return
        texts = [self._passages.text(p) for p in self._passages.passages]
        questions = [prompts_short_context.query(q) for q in prompts_short_context.CARD_QUERIES]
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
        vectors = self._card_vectors or [None] * len(prompts_short_context.CARD_QUERIES)
        found = [
            passage
            for question, vector in zip(prompts_short_context.CARD_QUERIES, vectors, strict=True)
            for passage in self._passages.search(question, vector, CARD_TOP)
        ]
        room = self._room(
            prompts_short_context.card_task(self._job.publication),
            prompts_short_context.card_schema(self._job.publication),
        )
        front = self._front(min(CARD_FRONT, room * 2 // 5))
        rest = max(0, min(CARD_PASSAGES, room - len(front) - 2))
        text = f"{front}\n\n{self._passages.render(retrieve.merge(found), rest)}"
        return prompts_short_context.passages_block(text, self._title)

    def _room(self, task: str, schema: dict[str, Any]) -> int:
        """The characters of paper that one call can hold with this task and schema."""
        fixed = len(self._system) + len(task) + len(json.dumps(schema, separators=(",", ":")))
        return max(2_000, INPUT_CHARS - fixed - MARGIN - len(prompts.RETRY_LINE))

    async def _ask_gate(self) -> tuple[bool, str]:
        publication = self._job.publication
        task, schema = (
            prompts_short_context.card_task(publication),
            prompts_short_context.card_schema(publication),
        )
        paper = self._card_paper()
        for wait in (*DOWN_WAITS, None):
            try:
                card, proposed = await self._ask_json(
                    task, schema, CARD_TOKENS, LEAST_CARD, read_card, paper
                )
                break
            except RunError as error:
                # The card is also the machine learning check, so without it the run cannot go on.
                if error.code != "provider_down" or wait is None:
                    raise
                await asyncio.sleep(wait)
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
        await self._send_all([])

    def _query(self, path: str) -> str:
        own = "; ".join(self._card.own_models)
        query = prompts_short_context.field_query(path)
        # The model's name helps only where the question is about the model. Elsewhere it pulls
        # in passages about the model instead of the data or the results.
        about_model = (
            path.split("/")[0] in ("optimization", "model") and path != "model/availability"
        )
        return f"{query} The paper's own model: {own}" if own and about_model else query

    async def _draft_fields(self) -> None:
        queries = [self._query(p) for p in PATHS]
        vectors: list[list[float] | None] = [None] * len(PATHS)
        if self._by_meaning:
            found = await self._embed([prompts_short_context.query(q) for q in queries])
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
            if self._gave_up or self._late():
                # The provider stopped answering, or time is nearly up: no more calls, and the
                # drafts so far are kept.
                said = "The provider stopped answering." if self._gave_up else LATE
                self._handled += 1
                failed.append(RunError("provider_down", said))
                await self._progress()
                return
            task, schema = (
                prompts_short_context.field_task(path, self._card.text()),
                prompts_short_context.field_schema(path),
            )
            room = self._room(task, schema)
            words = f"{query} {prompts_short_context.FIELD_WORDS.get(path, '')}"
            found = self._passages.search_fill(words, vector, room, FIELD_MOST)
            paper = prompts_short_context.passages_block(
                self._passages.render(found, room), self._title
            )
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
                    # One field that fails never ends the run. Only several in a row stop it asking.
                    down = error.code == "provider_down"
                    self._down_in_a_row = self._down_in_a_row + 1 if down else 0
                    self._gave_up = self._gave_up or self._down_in_a_row >= DOWN_FIELDS
                    failed.append(error)
                else:
                    self._down_in_a_row = 0
                    self._drafts[path] = await self._checked(answer)
                break
        self._handled += 1
        await self._progress()

    def _late(self) -> bool:
        """True near the end of the run's time."""
        return (
            time.monotonic() > self._started + (self._job.run_seconds or RUN_SECONDS) - LATE_MARGIN
        )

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


def make(job: Any, emit: Any, mode: str) -> Run:
    """The run of a mode, named by its id or its old number."""
    # The details have their own words and read the whole paper in every mode.
    if modes.of(mode) is modes.SHORT_CONTEXT and job.task != "details":
        return Run3(job, emit)
    return mode_large.make(job, emit, mode)
