"""Turns the events of a finished run into one DOME schema v1.0.0 document and a file of evidence.

The document holds what DOME Registry v3 and the schema expect: the publication, the 21 fields
under dataset, optimization, model and evaluation, `public`, `isAiGenerated` and the tags. It is
checked against the vendored JSON Schema before it is returned.

The evidence is kept apart, because the schema has no place for it: for each field the quote, its
page and document, whether the quote was found in the paper, and which model and prompt wrote it.

A field the paper says nothing about keeps the words "Not enough information is available", as in
the Registry, which counts it as not reported. A field with no answer at all, because a section
failed, is an empty string.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from jsonschema.validators import Draft202012Validator, validator_for

from .core.fields import NULL_TEXT, PATHS, SECTIONS
from .resources import data

SCHEMA_VERSION = "1.0.0"
PUBLICATION_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid", "pmcid")
# The fields that a run reads from the paper itself. The journal comes only from the caller.
READ_FROM_PAPER = frozenset({"title", "authors", "year", "doi", "pmid", "pmcid"})
MAX_TAGS = 50
MAX_TAG = 100


class Invalid(ValueError):
    """The document does not fit DOME schema v1.0.0. `problems` lists where and why."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Draft:
    entry: dict[str, Any]
    evidence: dict[str, Any]


@lru_cache(maxsize=1)
def schema() -> dict[str, Any]:
    text = data("schema", "v1.0.0", "dome-registry-schema.json").read_text(encoding="utf-8")
    return json.loads(text)


def validate(entry: Mapping[str, Any]) -> None:
    """Raises Invalid when the document does not fit the schema or leaves out one of the 21."""
    found = schema()
    checker = validator_for(found, default=Draft202012Validator)(found)
    problems = [
        f"{'/'.join(map(str, e.absolute_path)) or 'document'}: {e.message}"
        for e in sorted(checker.iter_errors(entry), key=lambda e: list(e.absolute_path))
    ]
    for section, names in SECTIONS.items():
        given = entry.get(section)
        given = given if isinstance(given, Mapping) else {}
        problems += [f"{section}/{name}: missing" for name in names if name not in given]
    if entry.get("isAiGenerated") is not True:
        problems.append("isAiGenerated: must be true for a draft made by Copilot")
    if problems:
        raise Invalid(problems)


def tally(entry: Mapping[str, Any], evidence: Mapping[str, Any]) -> tuple[int, int]:
    """How many of the 21 fields have an answer, and how many of those a quote found in the paper.

    "Not enough information is available" and an empty field are not answers.
    """
    fields = evidence.get("fields")
    fields = fields if isinstance(fields, Mapping) else {}
    answered = found = 0
    for section, names in SECTIONS.items():
        given = entry.get(section)
        given = given if isinstance(given, Mapping) else {}
        for name in names:
            value = given.get(name)
            if not isinstance(value, str) or not value.strip() or value.strip() == NULL_TEXT:
                continue
            answered += 1
            seen = fields.get(f"{section}/{name}")
            if isinstance(seen, Mapping) and seen.get("quoteVerified") is True:
                found += 1
    return answered, found


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _value(event: Mapping[str, Any] | None) -> str:
    value = event.get("value") if event else None
    return value if isinstance(value, str) else ""


def _tags(tags: Sequence[str]) -> list[str]:
    kept = [_text(t)[:MAX_TAG] for t in tags]
    return list(dict.fromkeys(t for t in kept if t))[:MAX_TAGS]


def build(
    events: Iterable[Mapping[str, Any]],
    *,
    publication: Mapping[str, str] | None = None,
    tags: Sequence[str] = (),
    public: bool = False,
    host: str | None = None,
) -> Draft:
    """The document and its evidence from the events of one answers run.

    `publication` holds what the caller knows from a record such as Europe PMC. It comes before
    what the run read from the paper, which fills only the fields that are still empty. `host` is
    the host of the model address, for the evidence. Detail events are not part of v1.0.0 and are
    left out.
    """
    answers: dict[str, Mapping[str, Any]] = {}
    printed: dict[str, Mapping[str, Any]] = {}
    started: Mapping[str, Any] = {}
    finished = False
    for event in events:
        kind = event.get("type")
        if kind == "answer" and event.get("path") in PATHS:
            answers[event["path"]] = event
        elif kind == "publication" and event.get("field") in READ_FROM_PAPER:
            printed.setdefault(event["field"], event)
        elif kind == "started":
            started = event
        elif kind == "done":
            finished = True
    model, version = started.get("model"), started.get("promptVersion")

    given = {k: _text(v) for k, v in (publication or {}).items() if k in PUBLICATION_FIELDS}
    paper = {k: _text(e.get("value")) for k, e in printed.items()}
    entry_publication: dict[str, Any] = {
        name: given.get(name) or paper.get(name, "") for name in PUBLICATION_FIELDS
    }
    entry_publication["tags"] = _tags(tags)
    entry: dict[str, Any] = {
        "x-dome-schema-version": SCHEMA_VERSION,
        "publication": entry_publication,
        "public": public,
        "isAiGenerated": True,
        "tags": _tags(tags),
    }
    for section, names in SECTIONS.items():
        entry[section] = {name: _value(answers.get(f"{section}/{name}")) for name in names}
    validate(entry)

    fields: dict[str, Any] = {}
    for path in PATHS:
        if path not in answers:
            continue
        event = answers[path]
        empty = event.get("value") == NULL_TEXT or not event.get("quote")
        fields[path] = {
            "quote": None if empty else event.get("quote"),
            "page": None if empty else event.get("page"),
            "document": event.get("document", 0),
            "quoteVerified": False if empty else event.get("quoteVerified") is True,
            "model": model,
            "host": host,
            "promptVersion": version,
        }
    evidence = {
        "schemaVersion": SCHEMA_VERSION,
        "model": model,
        "host": host,
        "promptVersion": version,
        "finished": finished,
        "fields": fields,
        "publication": {
            name: {"value": paper[name], "page": printed[name].get("page")}
            for name in PUBLICATION_FIELDS
            if name in paper and not given.get(name)
        },
    }
    return Draft(entry, evidence)
