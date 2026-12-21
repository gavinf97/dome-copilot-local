"""The words of the large model mode, from its prompt files (promptfiles.py).

The system text and the paper are the same for every call, as in the small model mode, so a
provider cache serves them. All the questions follow the paper in the same words each time, so the
cache serves them too.
"""

import json
from functools import lru_cache
from typing import Any

from . import promptfiles, prompts, publication
from .fields import NULL_TEXT, PATHS, SECTION_LABELS, SECTIONS

KINDS = ("wrong", "unsupported", "contradiction", "repeated", "wrong_field", "missed")
NOTE_KINDS = ("contradiction", "repeated")

REMINDER = promptfiles.text("shared/reminder.md")
_RULES = promptfiles.text("large/rules.md")


def _questions(section: str) -> str:
    # The same words as in the small model mode, so both ask the same questions.
    return "\n\n".join(
        f'### Field "{section}/{name}"\n\n{prompts.questions(section, name)}'
        for name in SECTIONS[section]
    )


@lru_cache(maxsize=1)
def all_questions() -> str:
    blocks = [f"## {SECTION_LABELS[s]} section\n\n{_questions(s)}" for s in SECTIONS]
    return promptfiles.render(
        "large/all-questions.jinja",
        count=len(PATHS),
        sections=len(SECTIONS),
        questions="\n\n".join(blocks),
    )


# The reason in the example of the review. A model that copies it has given no reason.
EXAMPLE_REASON = "One short sentence."


@lru_cache(maxsize=1)
def draft_all_task() -> str:
    example = '{"answers": {\n' + prompts.rows(list(PATHS)) + "\n}}"
    task = promptfiles.render(
        "large/draft-all.jinja", rules=_RULES, reminder=REMINDER, example=example
    )
    return f"{all_questions()}\n\n{task}"


@lru_cache(maxsize=8)
def section_task(section: str) -> str:
    return f"{prompts.section_task(section)}\n\n{_RULES}\n\n{REMINDER}"


def review_task(drafts: list[dict[str, Any]]) -> str:
    text = json.dumps(drafts, ensure_ascii=False, indent=0)
    task = promptfiles.render(
        "large/final-check.jinja", rules=_RULES, drafts=text, reminder=REMINDER, null=NULL_TEXT
    )
    return f"{all_questions()}\n\n{task}"


PUBLICATION_FIELDS = promptfiles.text("shared/publication-fields.md")

_PUBLICATION_FORM = promptfiles.text("large/publication-form.md")


@lru_cache(maxsize=2)
def gate_task(strict: bool = False) -> str:
    publication = f"{PUBLICATION_FIELDS}\n\n{_PUBLICATION_FORM}"
    return f"{prompts.gate_task(strict)}\n\n{publication}\n\n{REMINDER}"


def gate_schema() -> dict[str, Any]:
    fields = prompts.object_schema({key: {"type": "string"} for key in publication.FIELDS})
    return prompts.object_schema({**prompts.gate_schema()["properties"], "publication": fields})


def draft_all_schema() -> dict[str, Any]:
    answer = prompts.object_schema({"value": prompts.LINES, **prompts.PLACE})
    return prompts.object_schema({"answers": prompts.object_schema(dict.fromkeys(PATHS, answer))})


def review_schema() -> dict[str, Any]:
    text = {"type": "string"}
    path = {"type": "string", "enum": list(PATHS)}
    change = prompts.object_schema(
        {
            "path": path,
            "kind": {"type": "string", "enum": list(KINDS)},
            "value": prompts.LINES,
            **prompts.PLACE,
            "reason": text,
        }
    )
    note = prompts.object_schema(
        {
            "paths": {"type": "array", "items": path},
            "kind": {"type": "string", "enum": list(NOTE_KINDS)},
            "reason": text,
        }
    )
    return prompts.object_schema(
        {
            "changes": {"type": "array", "items": change},
            "notes": {"type": "array", "items": note},
        }
    )
