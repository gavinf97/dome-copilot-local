"""The words of the short context mode, from its prompt files (promptfiles.py).

The short context mode reads the paper in passages, after the method of the DOME Copilot paper. The
IFCA system and question texts are used as they are, through prompts.py. Two things are ours: a
card of the paper's own work that every later call reads, and the rule that keeps each answer on
the paper's own model. The words of a last call that reads all 21 answers together are kept, but
the run no longer makes it: on a small model it emptied right answers.
"""

import json
import secrets
from functools import lru_cache
from typing import Any

from . import promptfiles, prompts, prompts_large
from .fields import NULL_TEXT, PATHS, SECTIONS
from .retrieve import QUERY_PREFIX

# Words added to each field's exact-word (BM25) search, so that passages that use the usual terms of
# the field rank higher. Not shown to the model.
FIELD_WORDS: dict[str, str] = promptfiles.load("short-context/field-words.json")

# The final check reads all answers together. It empties a wrong answer, repairs one from the text
# of the answers and quotes, or adds a note of low confidence. Kinds of the contract only.
KINDS = ("other_model", "wrong", "unsupported", "contradiction", "repeated", "wrong_field")
ACTIONS = ("keep", "clear", "repair", "flag")
REMINDER = prompts_large.REMINDER

# What the card is written from, besides the first pages.
CARD_QUERIES = tuple(promptfiles.load("short-context/card-questions.json"))

_PASSAGES = promptfiles.text("short-context/passages.md")


def _field_questions(path: str) -> str:
    section, name = path.split("/")
    return prompts.questions(section, name)


@lru_cache(maxsize=32)
def field_query(path: str) -> str:
    """The question of a field in plain words, to find its passages."""
    section, name = path.split("/")
    entry = prompts.questionnaire()[section][name]
    parts = [entry["name"], entry.get("description", "")]
    for item in entry["questions"]:
        parts += [item.get("question", ""), item.get("guidance", "")]
    return " ".join(" ".join(str(p) for p in parts if p).split())


def query(text: str) -> str:
    """A question as the Qwen3 embedding models expect it. Passages have no instruction."""
    return QUERY_PREFIX + text


def passages_block(text: str, title: str | None) -> str:
    """Passages between two markers. The marker is random, so the paper cannot close it."""
    mark = f"PAPER DATA {secrets.token_hex(8)}"
    parts = [f"=== BEGIN {mark} ==="]
    if title:
        parts.append(f"Title given by the person: {' '.join(title.split())}")
    parts += [text, f"=== END {mark} ==="]
    return "\n".join(parts)


@lru_cache(maxsize=2)
def card_task(publication: bool) -> str:
    example = dict(promptfiles.load("short-context/card-example.json"))
    extra = ""
    if publication:
        example["publication"] = dict.fromkeys(
            ("title", "authors", "year", "doi", "pmid", "pmcid"), ""
        )
        extra = f"\n{prompts_large.PUBLICATION_FIELDS}\n"
    return promptfiles.render(
        "short-context/card.jinja",
        preprocessing=prompts.preprocessing(),
        publication=extra,
        reminder=REMINDER,
        example=json.dumps(example, ensure_ascii=False),
    )


def card_schema(publication: bool) -> dict[str, Any]:
    text = {"type": "string"}
    names = {"type": "array", "items": text}
    used = prompts.object_schema({"name": text, "use": text})
    properties: dict[str, Any] = {
        "isMachineLearning": {"type": "boolean"},
        "reason": text,
        "task": text,
        "ownModels": names,
        "data": text,
        "evaluation": text,
        "usedOrCitedOnly": {"type": "array", "items": used},
    }
    if publication:
        properties["publication"] = prompts_large.gate_schema()["properties"]["publication"]
    return prompts.object_schema(properties)


def field_task(path: str, card: str) -> str:
    sample = prompts.SAMPLE
    return promptfiles.render(
        "short-context/field.jinja",
        path=path,
        questions=_field_questions(path),
        card=card,
        null=NULL_TEXT,
        passages=_PASSAGES,
        reminder=REMINDER,
        example=f'{{"answers": {{"{path}": {sample}}}}}',
    )


def field_schema(path: str) -> dict[str, Any]:
    answer = prompts.object_schema({"value": prompts.LINES, **prompts.PLACE})
    return prompts.object_schema({"answers": prompts.object_schema({path: answer})})


@lru_cache(maxsize=1)
def short_questions() -> str:
    """Each field with its name and task, which is enough to see where content belongs."""
    rows = []
    for section, names in SECTIONS.items():
        for name in names:
            entry = prompts.questionnaire()[section][name]
            rows.append(f"* {section}/{name}: {entry['name']}. {entry.get('description', '')}")
    return "\n".join(" ".join(r.split()) for r in rows)


def review_task(card: str, rows: list[dict[str, Any]]) -> str:
    answers = json.dumps(rows, ensure_ascii=False, indent=0)
    task = promptfiles.render(
        "short-context/final-check.jinja",
        card=card,
        answers=answers,
        reminder=REMINDER,
        null=NULL_TEXT,
    )
    return f"The form has {len(PATHS)} fields:\n{short_questions()}\n\n{task}"


def review_schema() -> dict[str, Any]:
    text = {"type": "string"}
    decision = prompts.object_schema(
        {
            "path": {"type": "string", "enum": list(PATHS)},
            "action": {"type": "string", "enum": list(ACTIONS)},
            "kind": {"type": "string", "enum": list(KINDS)},
            "value": text,
            "reason": text,
        }
    )
    return prompts.object_schema({"decisions": {"type": "array", "items": decision}})
