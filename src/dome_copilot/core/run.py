"""One run: read, check, draft. Sends events and keeps nothing."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeVar

from ..providers import Call, Caller, Completion, CutPrompt, LostCall
from . import detail_values, hostile, modes, parse, promptfiles, prompts, publication
from .cost import Ledger, estimate_tokens
from .details import schema as details_schema
from .errors import RunError
from .fields import NULL_TEXT, PATHS, SECTION_LABELS, SECTIONS
from .pdf import MAX_CHARACTERS, fault, read_paper
from .textutil import QuoteFinder, clean, strip_emails

log = logging.getLogger("dome_copilot.run")
T = TypeVar("T")
Emit = Callable[[dict[str, Any]], Awaitable[None]]

HEARTBEAT_SECONDS = 15
# The longest a whole run may take: a company's model, and a model on this computer or network,
# which may draft slowly on a laptop and costs nothing to wait for. draft.py chooses.
RUN_SECONDS = 1200
LOCAL_RUN_SECONDS = 3 * 60 * 60
# What shapes the calls of every mode is in the prompt files, prompts/shared/settings.json.
_SETTINGS = promptfiles.settings("shared")
PARALLEL_SECTIONS = _SETTINGS["parallel_sections"]
# Seconds to wait after each blank reply before asking again: a blank reply means a busy provider.
BUSY_WAITS = tuple(_SETTINGS["busy_waits"])
GATE_TOKENS = _SETTINGS["gate_tokens"]
SECTION_TOKENS = _SETTINGS["section_tokens"]
# A priced model. The longest of 30 real section replies took 872, and a hostile paper asks for
# more.
SHORT_SECTION = _SETTINGS["short_section"]
THINKING_EXTRA = _SETTINGS["thinking_extra"]
LEAST_GATE = _SETTINGS["least_gate"]
LEAST_SECTION = _SETTINGS["least_section"]
LEAST_SHORT = _SETTINGS["least_short"]
# A long paper is checked for machine learning by its start. The later calls hold the same start,
# so a provider cache serves it.
LONG_PAPER = _SETTINGS["long_paper"]
PAPER_START = _SETTINGS["paper_start"]
# With less room than this, more supplements are not worth reading.
ROOM = _SETTINGS["room"]
MAX_NOTES = _SETTINGS["max_notes"]


@dataclass
class Job:
    caller: Caller
    ledger: Ledger
    pdf_gate: asyncio.Semaphore
    pdfs: list[Path] = field(default_factory=list)
    text: str | None = field(default=None, repr=False)
    title: str | None = field(default=None, repr=False)
    thinking: bool = False
    task: str = "answers"
    # True when the entry has no title or identifier yet.
    publication: bool = False
    # The longest the run may take, RUN_SECONDS when not given.
    run_seconds: float | None = None
    # The details of a paper that was looked up by its identifier, to compare with the PDF.
    known: dict[str, str] | None = None


class Run:
    """The small model mode, and the paper details. The other modes change how answers are drafted
    and sent."""

    MODE = modes.SMALL.id
    # The stricter machine learning check is for large models only.
    STRICT_GATE = promptfiles.settings(MODE)["strict_check"]

    @property
    def version(self) -> str:
        """The mode and the version of its prompt files, as the run records them."""
        return modes.prompt_version(modes.DETAILS if self._details else self.MODE)

    def __init__(self, job: Job, emit: Emit) -> None:
        self._job = job
        self._emit = emit
        self._done = 0
        self._handled = 0
        self._details = job.task == "details"
        self._total = len(details_schema().details) if self._details else len(PATHS)
        self._system = prompts.details_system_prompt() if self._details else prompts.system_prompt()
        self._has_pages = True
        self._documents: list[list[str]] = []
        # Answers with a value and a quote that was found in the paper.
        self._verified = 0
        self._paper = ""
        self._paper_tokens = 0
        self._findings = hostile.Findings()
        self._left_out = 0
        short = job.ledger.priced and not job.thinking
        self._wanted = SHORT_SECTION if short else SECTION_TOKENS
        self._least = LEAST_SHORT if short else LEAST_SECTION

    async def execute(self) -> None:
        """Runs to the end. Faults become events. Only a cancel gets out."""
        beat = asyncio.create_task(self._heartbeat())
        try:
            async with asyncio.timeout(self._job.run_seconds or RUN_SECONDS):
                await self._steps()
        except RunError as error:
            await self._last_usage()
            await self._error(error, fatal=True)
        except TimeoutError:
            await self._last_usage()
            await self._error(
                RunError("provider_down", "The run took too long and was stopped."), fatal=True
            )
        except Exception as error:
            log.error("run failed with %s", type(error).__name__)
            await self._last_usage()
            await self._error(
                RunError(
                    "internal", "Something went wrong and nothing was saved, please try again."
                ),
                fatal=True,
            )
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beat

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            await self._progress()

    async def _steps(self) -> None:
        await self._stage("reading", "Reading the paper.")
        await self._read()
        await self._emit(
            {
                "type": "started",
                "model": self._job.caller.model,
                "promptVersion": self.version,
                "pages": sum(len(d) for d in self._documents) if self._has_pages else 0,
                "characters": sum(len(p) for d in self._documents for p in d),
            }
        )
        for warning in self._findings.warnings:
            await self._warning(warning)
        if self._job.known and self._job.pdfs:
            for message in publication.mismatch(
                self._job.known, self._documents, pages=self._has_pages
            ):
                await self._emit(
                    {
                        "type": "warning",
                        "code": publication.MISMATCH,
                        "message": message,
                        "document": 0,
                        "page": None,
                    }
                )
        await self._index()
        await self._stage("checking", "Checking that the paper uses machine learning.")
        await self._check()
        await self._stage("drafting", "Drafting details." if self._details else "Drafting answers.")
        await self._progress()
        await self._draft()
        if not self._details and not self._verified:
            # Nothing the model wrote could be found in the paper, so the draft is of no use.
            await self._warning({"code": "draft_unusable", "document": 0, "page": None})
        await self._emit({"type": "done", "answers": self._done})

    async def _index(self) -> None:
        """The small and large model modes send the whole paper, so there is nothing to index."""

    async def _read(self) -> None:
        job = self._job
        if job.text is not None:
            self._has_pages = False
            text = clean(job.text)
            if len(text) > MAX_CHARACTERS:
                raise fault("too_long")
            if len("".join(text.split())) < 200:
                raise RunError("no_text", "The open full text is empty, please add the PDF.")
            self._documents.append(await self._made_safe(0, [text]))
        else:
            await self._read_files()
        self._title = strip_emails(hostile.tidy(clean(job.title))[0]) if job.title else None
        self._paper = prompts.paper_block(self._documents, self._title, pages=self._has_pages)
        self._paper_tokens = estimate_tokens(self._system + self._paper)
        self._finder = QuoteFinder(self._documents)
        self._guard = hostile.Guard(
            self._documents, self._findings, self._system, prompts.refused_examples()
        )
        if self._details:
            self._evidence = detail_values.Evidence(self._documents)

    async def _read_files(self) -> None:
        """The paper, then the supplements as long as there is room for their text."""
        used = full = 0
        for number, path in enumerate(self._job.pdfs):
            pages: list[str] = []
            try:
                if used < MAX_CHARACTERS - ROOM:
                    pages = await self._read_file(number, path)
                else:
                    full += 1
            except RunError as error:
                if number == 0:
                    raise
                await self._leave_out(number, error)
            finally:
                path.unlink(missing_ok=True)
            size = sum(len(p) for p in pages)
            if used + size > MAX_CHARACTERS:
                if number == 0:
                    raise fault("too_long")
                full += 1
                pages, size = [], 0
            used += size
            # Left out files keep their number, because answers name a document by it.
            self._documents.append(pages)
        if full:
            files = "supplementary file was" if full == 1 else "supplementary files were"
            note = f"{full} {files} left out, because the text is as long as a run can take."
            await self._error(RunError("too_long", note), fatal=False)

    async def _read_file(self, number: int, path: Path) -> list[str]:
        async with self._job.pdf_gate:
            paper = await read_paper(path)
        pages = await self._made_safe(number, paper.pages)
        if pages:
            self._findings.hidden(paper.hidden, number)
            if paper.scans:
                self._findings.add("scan", number)
            if paper.unchecked:
                self._findings.add("not_drawn", number)
        return pages

    async def _leave_out(self, number: int, error: RunError) -> None:
        self._left_out += 1
        if self._left_out > MAX_NOTES:
            return
        note = f"Supplementary file {number} was left out. {error.message}"
        await self._error(RunError(error.code, note), fatal=False)

    async def _made_safe(self, number: int, pages: list[str]) -> list[str]:
        """The pages as they are sent. A file that would only waste the run is refused unsent."""
        # Checked first: what is dropped as padding must not hide that the file is nothing else.
        raw = "\n".join(pages)
        found = hostile.Findings()
        cleaned = hostile.clean_document(pages, number, found, numbered=self._has_pages)
        text = "\n".join(cleaned)
        problem = None
        if hostile.is_padding(raw) or hostile.is_padding(text):
            problem = "It is mostly the same text again and again."
        elif not hostile.is_words(text):
            problem = "It has very few words."
        if problem:
            error = RunError("bad_pdf", f"This file was not sent to the model. {problem}")
            raise error
        for item in found.warnings:
            self._findings.add(**item)
        self._findings.flagged += found.flagged
        return [strip_emails(p) for p in cleaned]

    async def _ask(
        self,
        task: str,
        schema: dict[str, Any],
        wanted: int,
        least: int,
        paper: str | None = None,
    ) -> Completion:
        job = self._job
        if job.thinking:
            wanted += THINKING_EXTRA
        expected = self._paper_tokens + estimate_tokens(task)
        while True:
            try:
                limit, held = job.ledger.hold(expected, wanted, least)
                break
            except RunError:
                # The worst cost of another call is held back. Wait for its real cost.
                if not job.ledger.waiting:
                    raise
                await asyncio.sleep(0.2)
        call = Call(self._system, paper or self._paper, task, schema, limit)
        try:
            result = await job.caller.ask(call)
        except LostCall as lost:
            job.ledger.lost(held)
            await self._usage()
            raise lost.error from None
        except CutPrompt as cut:
            # The call was made, so it counts, but its answer rests on part of the prompt.
            used = cut.completion
            job.ledger.settle(held, used.input_miss, used.input_hit, used.output)
            await self._usage()
            raise
        except RunError:
            job.ledger.release(held)
            raise
        except asyncio.CancelledError:
            job.ledger.lost(held)
            raise
        job.ledger.settle(held, result.input_miss, result.input_hit, result.output)
        counted = result.input_miss + result.input_hit
        if counted and paper is None:
            # The provider's own count replaces the cautious estimate for later calls.
            self._paper_tokens = max(1, int(counted * 1.05))
        await self._usage()
        return result

    async def _ask_json(
        self,
        task: str,
        schema: dict[str, Any],
        wanted: int,
        least: int,
        read: Callable[[str], T],
        paper: str | None = None,
    ) -> T:
        """Asks again when the output is blank or not valid JSON.

        A blank reply means the provider is busy, as AI4EOSC is under load: wait and ask again, a
        few times. Output that is not valid JSON is asked for once more. Output that ran to its
        limit is not asked for again, since a second try would run as far.
        """
        waits = iter(BUSY_WAITS)
        suffix = ""
        while True:
            try:
                result = await self._ask(task + suffix, schema, wanted, least, paper)
            except RunError as error:
                # The line that asks again can take a paper that only just fitted past the limit
                # of the model. Then this part has no usable answer, and the rest goes on.
                if not suffix or error.code != "too_long":
                    raise
                break
            if result.declined:
                raise RunError(
                    "internal", "The model declined to answer, please try another model."
                )
            if not result.text.strip() and not result.cut_short:
                wait = next(waits, None)
                if wait is None:
                    break
                log.info("blank reply, waiting %s s before asking again", wait)
                await asyncio.sleep(wait)
                continue
            try:
                return read(result.text)
            except parse.BadOutput:
                log.info("output not usable, cut short %s", result.cut_short)
                if (result.cut_short and result.text.strip()) or suffix:
                    break
                suffix = prompts.RETRY_LINE
        raise RunError("internal", "The model gave no usable answers, please try again.")

    async def _check(self) -> None:
        answer, reason = await self._ask_gate()
        reason = self._guard.links(reason)
        await self._emit({"type": "gate", "isMachineLearning": answer, "reason": reason})
        if not answer:
            raise RunError(
                "not_ml",
                "Copilot found no machine learning method in this paper, but you can still fill "
                "in the form by hand.",
            )

    async def _ask_gate(self) -> tuple[bool, str]:
        return await self._ask_json(
            prompts.gate_task(self.STRICT_GATE),
            prompts.gate_schema(),
            GATE_TOKENS,
            LEAST_GATE,
            parse.gate,
            self._start_of_paper(),
        )

    def _start_of_paper(self) -> str | None:
        """Only for a priced model and a long paper."""
        if not self._job.ledger.priced or len(self._paper) <= LONG_PAPER:
            return None
        end = self._paper.rsplit("\n", 1)[-1]
        return f"{self._paper[:PAPER_START]}\n[The rest of the paper is not shown here]\n{end}"

    async def _draft(self) -> None:
        slots = asyncio.Semaphore(PARALLEL_SECTIONS)
        first: RunError | None = None
        try:
            async with asyncio.TaskGroup() as group:
                for name in SECTIONS:
                    group.create_task(self._section(name, slots))
        except* RunError as faults:
            first = next(e for e in faults.exceptions if isinstance(e, RunError))
        if first is not None:
            raise first

    async def _section(self, name: str, slots: asyncio.Semaphore) -> None:
        draft = self._section_details if self._details else self._section_answers
        async with slots:
            try:
                await draft(name)
            except RunError as error:
                # One section that fails leaves the others to finish.
                if error.code not in ("internal", "cost_cap", "provider_down"):
                    raise
                label = SECTION_LABELS[name]
                await self._error(
                    RunError(error.code, f"The {label} section has no drafts. {error.message}"),
                    fatal=False,
                )
                return
        await self._progress()

    async def _section_answers(self, name: str) -> None:
        answers = await self._ask_json(
            self._section_prompt(name),
            prompts.section_schema(name),
            self._wanted,
            self._least,
            lambda text: self._read_answers(text, name),
        )
        for answer in answers:
            await self._keep(await self._checked(answer))

    def _section_prompt(self, name: str) -> str:
        return prompts.section_task(name)

    async def _keep(self, answer: parse.Answer) -> None:
        self._handled += 1
        await self._send(answer)

    async def _send(self, answer: parse.Answer) -> None:
        self._done += 1
        source = self._source(answer, self._find(answer))
        if answer.value != NULL_TEXT and source["quoteVerified"]:
            self._verified += 1
        await self._emit({"type": "answer", "path": answer.path, "value": answer.value, **source})

    async def _section_details(self, name: str) -> None:
        schema = details_schema()
        drafts = await self._ask_json(
            prompts.details_task(name),
            prompts.details_schema(name),
            self._wanted,
            self._least,
            lambda text: detail_values.read_section(text, schema, name),
        )
        for draft in drafts:
            place = self._find(draft)
            value = detail_values.typed(draft, schema, self._evidence, place)
            if value is None:
                continue
            words = (
                value
                if isinstance(value, str)
                else " ".join(map(str, value))
                if isinstance(value, list)
                else ""
            )
            if self._guard.refuses(words, draft.quote):
                await self._removed(draft.document, place)
                continue
            if draft.detail.type == "text":
                value = self._guard.links(words)
            if value == "not_reported":
                # Nothing in the paper can support that it says nothing.
                draft, place = replace(draft, quote=None, page=None, document=0), None
            self._done += 1
            await self._emit(
                {
                    "type": "detail",
                    "path": draft.detail.path,
                    "key": draft.detail.key,
                    "value": value,
                    **self._source(draft, place),
                }
            )
        self._handled += len(schema.section(name))

    @staticmethod
    def _read_answers(text: str, name: str) -> list[parse.Answer]:
        answers = parse.section(text, name)
        if hostile.one_text_everywhere([a.value for a in answers if a.value != NULL_TEXT]):
            raise parse.BadOutput
        return answers

    async def _checked(self, answer: parse.Answer) -> parse.Answer:
        """The answer without links that are not in the paper, or blank if it must not be used."""
        if answer.value == NULL_TEXT:
            return answer
        if self._guard.refuses(answer.value, answer.quote):
            await self._removed(answer.document, self._find(answer))
            return parse.Answer(answer.path, NULL_TEXT, None, None, 0)
        return parse.with_value(answer, self._guard.links(answer.value))

    async def _removed(self, document: int, place: tuple[int, int] | None) -> None:
        page = place[1] if place and self._has_pages else None
        await self._warning({"code": "answer_removed", "document": document, "page": page})

    async def _warning(self, item: dict[str, Any]) -> None:
        await self._emit({"type": "warning", "message": hostile.MESSAGES[item["code"]], **item})

    def _find(self, draft: parse.Answer | detail_values.Draft) -> tuple[int, int] | None:
        if not draft.quote:
            return None
        return self._finder.find(draft.quote, draft.document, draft.page)

    def _source(
        self, draft: parse.Answer | detail_values.Draft, place: tuple[int, int] | None
    ) -> dict[str, Any]:
        """The quote and where it is. A place that was found replaces what the model said."""
        document, page = place or (draft.document, draft.page)
        if document >= len(self._documents):
            document, page = 0, None
        if place is None and page and page > len(self._documents[document]):
            page = None
        return {
            "quote": draft.quote,
            "page": page if self._has_pages and draft.quote else None,
            "document": document,
            "quoteVerified": place is not None,
        }

    async def _stage(self, stage: str, message: str) -> None:
        await self._emit({"type": "stage", "stage": stage, "message": message})

    async def _progress(self) -> None:
        await self._emit({"type": "progress", "done": self._handled, "total": self._total})

    async def _usage(self) -> None:
        ledger = self._job.ledger
        await self._emit(
            {
                "type": "usage",
                "inputTokens": ledger.input_tokens,
                "outputTokens": ledger.output_tokens,
                "costUsd": ledger.cost_usd,
            }
        )

    async def _last_usage(self) -> None:
        # A call that was cancelled counts in full, and no event has said so yet.
        ledger = self._job.ledger
        if ledger.input_tokens or ledger.spent:
            await self._usage()

    async def _error(self, error: RunError, *, fatal: bool) -> None:
        await self._emit(
            {"type": "error", "code": error.code, "message": error.message, "fatal": fatal}
        )
