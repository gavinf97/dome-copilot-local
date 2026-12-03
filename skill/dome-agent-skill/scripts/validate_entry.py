#!/usr/bin/env python3
"""Checks a DOME answers file and turns it into a DOME schema v1.0.0 entry.

Give it the skill's answers file (dome-answers.json). It checks that all 21 fields are there,
that each answer has a source, a quote and a confidence, and that the text fits the limits of
DOME Registry v3. It then builds the plain v1.0.0 entry and checks it against
references/dome-schema-v1.0.0.json. With --entry-out it writes that entry when all is valid.

A plain v1.0.0 entry can be checked too: then only the schema and the 21 fields are checked.

Usage:
    python3 validate_entry.py dome-answers.json [--entry-out dome-entry.json]
    python3 validate_entry.py dome-entry.json

Prints one JSON object on stdout. Exit code 0 when valid, 1 when not, 2 when the input cannot be
read.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dome_common import (  # noqa: E402
    CONFIDENCE,
    LIMITS,
    NULL_TEXT,
    PATHS,
    PUBLICATION_KEYS,
    SCHEMA_PATH,
    SECTIONS,
    emit,
    is_answers_file,
    is_null,
    load_json,
)

SOURCE = re.compile(r"^(paper|none|supplementary:.+|external:https?://\S+)$")


def _problem(path: str, message: str) -> dict:
    return {"path": path, "message": message}


def check_answers(data: dict) -> list[dict]:
    """Problems with the answers file itself, before it becomes an entry."""
    problems: list[dict] = []
    answers = data.get("answers") or {}
    for path in PATHS:
        if path not in answers:
            problems.append(_problem(path, f"This field is missing, so answer it or write '{NULL_TEXT}'."))
    for path in sorted(set(answers) - set(PATHS)):
        problems.append(_problem(path, "This is not one of the 21 fields of schema v1.0.0."))

    for path in PATHS:
        answer = answers.get(path)
        if path not in answers:
            continue
        if not isinstance(answer, dict):
            problems.append(_problem(path, "Each answer must be an object with value, source, quote and confidence."))
            continue
        value = answer.get("value")
        if not isinstance(value, str) or not value.strip():
            problems.append(_problem(path, f"The value is empty, so answer it or write '{NULL_TEXT}'."))
            continue
        if len(value) > LIMITS["answer"]:
            problems.append(_problem(path, f"The value is longer than {LIMITS['answer']} characters."))
        confidence = answer.get("confidence")
        if confidence not in CONFIDENCE:
            problems.append(_problem(path, "Confidence must be high, medium or low."))
        source = str(answer.get("source") or "")
        if not SOURCE.match(source):
            problems.append(_problem(
                path, "Source must be paper, supplementary:<file>, external:<url>, or none for an empty field."))
        quote = answer.get("quote")
        if is_null(value):
            if source not in ("", "none") and not quote:
                problems.append(_problem(path, "An empty field has no quote, so set its source to none."))
            continue
        if source == "none":
            problems.append(_problem(path, "An answer with text needs a source other than none."))
        if not isinstance(quote, str) or not quote.strip():
            problems.append(_problem(path, "This answer has no quote, so add the exact words from the paper."))
        elif len(quote) > LIMITS["quote"]:
            problems.append(_problem(path, f"The quote is longer than {LIMITS['quote']} characters, so shorten it."))
        page = answer.get("page")
        if page is not None and (not isinstance(page, int) or page < 1):
            problems.append(_problem(path, "The page must be a whole number from 1."))

    publication = data.get("publication") or {}
    if not isinstance(publication, dict):
        problems.append(_problem("publication", "The publication must be an object."))
        publication = {}
    if not str(publication.get("title") or "").strip():
        problems.append(_problem("publication/title", "The title is missing, so run resolve_publication.py."))
    year = str(publication.get("year") or "")
    if year and not re.fullmatch(r"\d{4}", year):
        problems.append(_problem("publication/year", "The year must have four digits."))
    if len(str(publication.get("title") or "")) > LIMITS["title"]:
        problems.append(_problem("publication/title", f"The title is longer than {LIMITS['title']} characters."))
    tags = publication.get("tags", data.get("tags", [])) or []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        problems.append(_problem("publication/tags", "Tags must be a list of text."))
    elif len(tags) > LIMITS["tags"] or any(len(t) > LIMITS["tag"] for t in tags):
        problems.append(_problem("publication/tags", f"Use up to {LIMITS['tags']} tags of {LIMITS['tag']} characters."))
    return problems


def to_entry(data: dict) -> dict:
    """The plain v1.0.0 entry: publication, tags and the 21 answers, with no evidence."""
    publication = data.get("publication") or {}
    tags = [t for t in (publication.get("tags", data.get("tags", [])) or []) if isinstance(t, str)]
    entry: dict = {
        "isAiGenerated": True,
        "tags": tags,
        "publication": {key: str(publication.get(key) or "") for key in PUBLICATION_KEYS},
    }
    entry["publication"]["tags"] = tags
    answers = data.get("answers") or {}
    for section, fields in SECTIONS.items():
        entry[section] = {}
        for field in fields:
            answer = answers.get(f"{section}/{field}")
            value = answer.get("value") if isinstance(answer, dict) else None
            entry[section][field] = value.strip() if isinstance(value, str) and value.strip() else NULL_TEXT
    return entry


def schema_problems(entry: dict, schema_path: str | Path = SCHEMA_PATH) -> list[dict]:
    try:
        from jsonschema import validators
    except ImportError:
        return [_problem("", "The jsonschema package is missing, so run: pip install -r scripts/requirements.txt")]
    schema = load_json(schema_path)
    validator = validators.validator_for(schema)(schema)
    problems = []
    for error in sorted(validator.iter_errors(entry), key=lambda e: list(e.absolute_path)):
        path = "/".join(str(p) for p in error.absolute_path)
        problems.append(_problem(path, f"Schema v1.0.0: {error.message}"))
    return problems


def entry_content_problems(entry: dict) -> list[dict]:
    """The schema does not require each field, but a Registry entry has all 21."""
    problems = []
    for path in PATHS:
        section, field = path.split("/")
        value = (entry.get(section) or {}).get(field)
        if not isinstance(value, str) or not value.strip():
            problems.append(_problem(path, f"This field is empty, so answer it or write '{NULL_TEXT}'."))
    return problems


def summary(data: dict) -> dict:
    answers = data.get("answers") or {}
    by_confidence = {c: 0 for c in CONFIDENCE}
    sources: dict[str, int] = {}
    filled = 0
    for path in PATHS:
        answer = answers.get(path) or {}
        if not isinstance(answer, dict):
            continue
        if answer.get("confidence") in by_confidence:
            by_confidence[answer["confidence"]] += 1
        if isinstance(answer.get("value"), str) and answer["value"].strip() and not is_null(answer["value"]):
            filled += 1
            kind = str(answer.get("source") or "").split(":", 1)[0]
            sources[kind] = sources.get(kind, 0) + 1
    return {"filled": filled, "not_reported": len(PATHS) - filled, "confidence": by_confidence, "sources": sources}


def validate(data: dict, schema_path: str | Path = SCHEMA_PATH) -> tuple[dict, dict]:
    """(report, entry) for an answers file or a plain entry."""
    if is_answers_file(data):
        problems = check_answers(data)
        entry = to_entry(data)
        problems += schema_problems(entry, schema_path)
        report = {"kind": "answers", **summary(data)}
    else:
        entry = data
        problems = schema_problems(entry, schema_path) + entry_content_problems(entry)
        report = {"kind": "entry"}
    report = {"valid": not problems, **report, "problems": problems}
    return report, entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a DOME answers file or entry against schema v1.0.0.")
    parser.add_argument("file", help="dome-answers.json, or a plain v1.0.0 entry")
    parser.add_argument("--entry-out", help="Write the plain v1.0.0 entry here (answers files only)")
    parser.add_argument("--schema", default=str(SCHEMA_PATH), help="The DOME schema v1.0.0 JSON")
    args = parser.parse_args(argv)

    try:
        data = load_json(args.file)
    except Exception as exc:  # noqa: BLE001
        emit({"valid": False, "error": str(exc)})
        return 2

    report, entry = validate(data, args.schema)
    if args.entry_out and report["kind"] == "answers" and report["valid"]:
        Path(args.entry_out).write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report["entry_written"] = args.entry_out
    emit(report)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
