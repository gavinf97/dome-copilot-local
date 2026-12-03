"""Evidence, the PDF report and the table for a set of checked answers.

The DOME document itself comes from `entry.build` in the full package. `document` here makes the
same shape without the schema check, for the stand-in services and tests.

The report and the table hold what a person needs to check the draft: each answer with its quote,
its page and whether the quote was found in the paper. Paper text and model answers are data here:
the PDF prints them as plain text, and the table keeps each value on one line and stops a
spreadsheet from reading one as a formula.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from importlib.resources import as_file
from typing import Any

from ..resources import data
from .labels import FIELDS, INTROS, LETTERS
from .services import (
    NULL_TEXT,
    PATHS,
    PUBLICATION_FIELDS,
    SECTION_LABELS,
    SECTIONS,
    Answer,
    RunInfo,
)

SCHEMA_VERSION = "1.0.0"


def reported(answer: Answer | None) -> bool:
    return answer is not None and bool(answer.value.strip()) and answer.value.strip() != NULL_TEXT


def document(answers: list[Answer], publication: Mapping[str, str]) -> dict[str, Any]:
    """A DOME v1.0.0 document in the shape `entry.build` makes, with no schema check."""
    by_path = {a.path: a for a in answers}
    entry: dict[str, Any] = {
        "x-dome-schema-version": SCHEMA_VERSION,
        "publication": {k: str(publication.get(k) or "") for k in PUBLICATION_FIELDS}
        | {"tags": []},
        "public": False,
        "isAiGenerated": True,
        "tags": [],
    }
    for section, names in SECTIONS.items():
        entry[section] = {
            name: by_path[f"{section}/{name}"].value if f"{section}/{name}" in by_path else ""
            for name in names
        }
    return entry


def evidence(answers: list[Answer], run: RunInfo) -> dict[str, Any]:
    """For each answer its quote and where it was found. An edited answer keeps no quote."""
    fields: dict[str, Any] = {}
    for answer in answers:
        kept = not answer.edited and bool(answer.quote)
        fields[answer.path] = {
            "quote": answer.quote if kept else None,
            "page": answer.page if kept else None,
            "document": answer.document if kept else None,
            "quoteVerified": answer.quote_verified if kept else False,
            "edited": answer.edited,
        }
    return {
        "schemaVersion": SCHEMA_VERSION,
        "provider": run.provider,
        "model": run.model,
        "promptVersion": run.prompt_version,
        "fields": fields,
        "warnings": list(run.warnings),
        "reviews": list(run.reviews),
    }


def _counts(answers: list[Answer]) -> tuple[int, int, int, int]:
    """Fields reported, quotes found, quotes given and answers edited."""
    by_path = {a.path: a for a in answers}
    count = sum(reported(by_path.get(p)) for p in PATHS)
    quoted = [a for a in answers if a.quote and not a.edited]
    found = sum(a.quote_verified for a in quoted)
    return count, found, len(quoted), sum(a.edited for a in answers)


def _notes(answers: list[Answer], run: RunInfo) -> list[str]:
    """Copilot's warnings and review notes, each with the fields it is about."""
    notes = []
    for note in (*run.warnings, *run.reviews):
        text = note.get("message") or note.get("reason") or ""
        if not text:
            continue
        names = [FIELDS[p][0] for p in note.get("paths", []) if p in FIELDS]
        notes.append(f"{', '.join(names)}: {text}" if names else text)
    return notes


# The table.

TABLE_COLUMNS = ("section", "field", "question", "answer", "quote", "page", "quote found", "edited")
# Every character that could end a line or a cell, so each row stays one line.
_BREAKS = re.compile(r"[\t\n\v\f\r\x1c-\x1e\x85\u2028\u2029]+")


def _cell(value: object) -> str:
    text = _BREAKS.sub(" ", str(value)).strip()
    # A spreadsheet reads a cell that starts with one of these as a formula.
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def table(answers: list[Answer]) -> str:
    """Tab separated values: a header and one line for each of the 21 fields."""
    by_path = {a.path: a for a in answers}
    rows = [TABLE_COLUMNS]
    for section, names in SECTIONS.items():
        for name in names:
            path = f"{section}/{name}"
            answer = by_path.get(path)
            kept = answer is not None and not answer.edited and bool(answer.quote)
            rows.append(
                (
                    SECTION_LABELS[section],
                    name,
                    FIELDS[path][1],
                    answer.value if answer else "",
                    answer.quote if kept and answer else "",
                    answer.page if kept and answer and answer.page else "",
                    "yes" if kept and answer and answer.quote_verified else "no",
                    "yes" if answer and answer.edited else "no",
                )
            )
    return "".join("\t".join(_cell(v) for v in row) + "\n" for row in rows)


# The PDF report, on A4 in the colours of the page, with DejaVu Sans for Greek letters and signs.

FONT = "dejavu"
NAVY = (16, 51, 68)
ORANGE = (246, 103, 41)
INK = (31, 41, 51)
MUTED = (82, 96, 109)
TINT = (233, 240, 244)
POSITIVE = (27, 122, 77)
CAUTION = (138, 85, 8)
# Control characters other than a new line, which a PDF cannot show.
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")


def _plain(text: str) -> str:
    return _CONTROL.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def pdf(answers: list[Answer], publication: Mapping[str, str], run: RunInfo) -> bytes:
    """The report as a PDF: the paper, the run, the counts, each answer with its quote, notes."""
    from fpdf import FPDF  # Loaded only when a report is made, as it brings fontTools.

    class Report(FPDF):
        def footer(self) -> None:
            self.set_y(-12)
            self.set_font(FONT, size=8)
            self.set_text_color(*MUTED)
            self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="C")

    title = _plain(publication.get("title") or "") or "Untitled paper"
    by_path = {a.path: a for a in answers}
    count, found, quoted, edited = _counts(answers)
    day = datetime.now(UTC).strftime("%d %B %Y").lstrip("0")

    doc = Report(format="A4")
    doc.set_margins(18, 16, 18)
    doc.set_auto_page_break(True, margin=18)
    doc.set_title(f"DOME Copilot draft: {title}")
    doc.set_creator("DOME Copilot")
    doc.set_lang("en-GB")

    def text(
        value: str, size: float = 10, color: tuple = INK, bold: bool = False, indent: float = 0
    ) -> None:
        doc.set_font(FONT, "B" if bold else "", size)
        doc.set_text_color(*color)
        doc.set_x(doc.l_margin + indent)
        doc.multi_cell(doc.epw - indent, size * 0.5, _plain(value), align="L")

    def room(height: float) -> None:
        if doc.get_y() + height > doc.page_break_trigger:
            doc.add_page()

    def heading(value: str) -> None:
        room(30)
        doc.ln(5)
        y = doc.get_y()
        doc.set_fill_color(*ORANGE)
        doc.rect(doc.l_margin, y, 1.4, 7, style="F")
        doc.set_font(FONT, "B", 14)
        doc.set_text_color(*NAVY)
        doc.set_x(doc.l_margin + 4)
        doc.cell(0, 7, value, new_x="LMARGIN", new_y="NEXT")
        doc.ln(1)

    def row(label: str, value: str) -> None:
        doc.set_font(FONT, "B", 9.5)
        doc.set_text_color(*MUTED)
        doc.cell(60, 5.5, label)
        doc.set_font(FONT, "", 9.5)
        doc.set_text_color(*INK)
        doc.multi_cell(doc.epw - 60, 5.5, _plain(value), align="L", new_x="LMARGIN")

    with (
        as_file(data("fonts", "DejaVuSans.ttf")) as regular,
        as_file(data("fonts", "DejaVuSans-Bold.ttf")) as bold,
    ):
        doc.add_font(FONT, "", regular)
        doc.add_font(FONT, "B", bold)
        doc.add_page()

        text("DOME COPILOT DRAFT", 9, ORANGE, bold=True)
        doc.ln(1)
        text(title, 17, NAVY, bold=True)
        doc.ln(3)
        doc.set_fill_color(*TINT)
        doc.set_font(FONT, "B", 10)
        doc.set_text_color(*INK)
        y = doc.get_y()
        doc.multi_cell(
            doc.epw,
            5.5,
            "These answers are drafts written by a model. A person must check each one against "
            "the paper before it is used.",
            align="L",
            fill=True,
            padding=(3, 4, 3, 5),
            new_x="LMARGIN",
        )
        doc.set_fill_color(*ORANGE)
        doc.rect(doc.l_margin, y, 1.4, doc.get_y() - y, style="F")
        doc.ln(4)

        for key, label in (("doi", "DOI"), ("pmid", "PMID"), ("pmcid", "PMCID")):
            if publication.get(key):
                row(label, publication[key])
        row("Model", run.model or "Not given")
        if run.provider:
            row("Service", run.provider)
        if run.prompt_version:
            row("Prompt version", run.prompt_version)
        row("Date", day)
        doc.ln(2)
        row("Fields reported", f"{count} of {len(PATHS)}")
        row("Quotes found in the paper", f"{found} of {quoted}")
        row("Answers edited by a person", str(edited))

        for section, names in SECTIONS.items():
            heading(f"{LETTERS[section]}. {SECTION_LABELS[section]}")
            text(INTROS[section], 9.5, MUTED)
            for name in names:
                path = f"{section}/{name}"
                answer = by_path.get(path)
                label, question, _ = FIELDS[path]
                room(25)
                doc.ln(3)
                text(label, 11, NAVY, bold=True)
                text(question, 9, MUTED)
                doc.ln(1)
                value = answer.value.strip() if answer else ""
                if value:
                    text(value, 10)
                else:
                    text("No answer", 10, MUTED)
                if answer is None:
                    continue
                doc.ln(1)
                if answer.edited:
                    text("Edited by a person, so the quote is not kept.", 9, CAUTION)
                elif answer.quote:
                    text(f"\u201c{answer.quote.strip()}\u201d", 9.5, MUTED, indent=5)
                    status = "found in the paper" if answer.quote_verified else "not found"
                    where = f"Page {answer.page}" if answer.page else ""
                    if where and answer.document:
                        where += f" of file {answer.document + 1}"
                    line = f"{where}, quote {status}" if where else f"Quote {status}"
                    color = POSITIVE if answer.quote_verified else CAUTION
                    text(line, 9, color, indent=5)
                elif reported(answer):
                    text("No quote", 9, MUTED)

        notes = _notes(answers, run)
        if notes:
            heading("Notes from Copilot")
            for note in notes:
                doc.ln(1)
                text(f"\u2022  {note}", 10)
        return bytes(doc.output())
