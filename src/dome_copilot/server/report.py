"""Evidence and the Markdown report for a set of checked answers.

The DOME document itself comes from `entry.build` in the full package. `document` here makes the
same shape without the schema check, for the stand-in services and tests.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from .labels import FIELDS, LETTERS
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


def markdown(answers: list[Answer], publication: Mapping[str, str], run: RunInfo) -> str:
    by_path = {a.path: a for a in answers}
    title = publication.get("title") or "Untitled paper"
    count = sum(reported(by_path.get(p)) for p in PATHS)
    quoted = [a for a in answers if a.quote and not a.edited]
    found = sum(a.quote_verified for a in quoted)
    edited = sum(a.edited for a in answers)
    day = datetime.now(UTC).strftime("%d %B %Y").lstrip("0")
    lines = [
        f"# DOME Copilot draft: {title}",
        "",
        f"Drafted with {run.model or 'an unnamed model'} on {day}. These answers are drafts "
        "written by a model, and a person must check each one before it is used.",
        "",
        f"- Fields reported: {count} of {len(PATHS)}",
        f"- Quotes found in the paper: {found} of {len(quoted)}",
        f"- Answers edited by a person: {edited}",
    ]
    for key in ("doi", "pmid", "pmcid"):
        if publication.get(key):
            lines.append(f"- {key.upper()}: {publication[key]}")
    for section, names in SECTIONS.items():
        lines += ["", f"## {LETTERS[section]}. {SECTION_LABELS[section]}"]
        for name in names:
            path = f"{section}/{name}"
            answer = by_path.get(path)
            lines += ["", f"### {FIELDS[path][0]}", ""]
            lines.append(answer.value.strip() if answer and answer.value.strip() else "No answer")
            if answer is None:
                continue
            if answer.edited:
                lines += ["", "Edited by a person, so the quote is not kept."]
            elif answer.quote:
                where = f"page {answer.page}" if answer.page else "the paper"
                mark = "found in the paper" if answer.quote_verified else "not found in the paper"
                lines += ["", f'> "{answer.quote}"', "", f"From {where}, {mark}."]
    notes = [w.get("message", "") for w in run.warnings] + [
        r.get("reason", "") for r in run.reviews
    ]
    notes = [n for n in notes if n]
    if notes:
        lines += ["", "## Notes from Copilot", ""] + [f"- {n}" for n in notes]
    return "\n".join(lines) + "\n"
