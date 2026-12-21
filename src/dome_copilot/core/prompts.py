"""Our wrapper around the IFCA prompts, for the answers and for the details that a person may ask
for after them. The words are in the prompt files (promptfiles.py): a change to one needs a new
version.

One call checks that the paper uses machine learning, then one call is made for each of the four
sections. Every call starts with the same system text and the same paper, so a provider cache
serves the repeated part. The sections are separate because a short JSON answer is cut off or left
blank less often, and a fault then costs one section.
"""

import json
import re
import secrets
from functools import lru_cache
from typing import Any

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from ..resources import data
from . import promptfiles
from .details import Detail, schema
from .fields import NULL_TEXT, SECTION_LABELS, SECTIONS

VENDOR = data("vendor", "dome-copilot")

_DATA = promptfiles.text("shared/paper-data.md")
_WRAPPER = promptfiles.text("shared/answer-rules.md")
_GATE = promptfiles.text("shared/check.md")
_STRICT_GATE = promptfiles.text("large/strict-check.md")
_DETAILS_WRAPPER = promptfiles.text("details/rules.md")

# One answer in the form the wrapper asks for, as the examples show it.
SAMPLE = json.dumps(promptfiles.load("shared/answer-example.json"), ensure_ascii=False)
# The same form, short, for the other rows of an example with many fields.
SHORT_SAMPLE = json.dumps(promptfiles.load("shared/answer-example-short.json"), ensure_ascii=False)


def rows(paths: list[str]) -> str:
    """The answers part of an example: the whole form once, then the short form."""
    out = [f'  "{p}": {SAMPLE if n == 0 else SHORT_SAMPLE}' for n, p in enumerate(paths)]
    return ",\n".join(out)


RETRY_LINE = "\n" + promptfiles.text("shared/retry.md")


def _environment() -> SandboxedEnvironment:
    return SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


def _read(name: str) -> str:
    return (VENDOR / name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def questionnaire() -> dict[str, Any]:
    return yaml.safe_load(_read("dome-questionnaire.yml"))


@lru_cache(maxsize=1)
def system_prompt() -> str:
    return f"{_ifca_system()}\n\n{_WRAPPER}\n\n{_DATA}"


@lru_cache(maxsize=1)
def details_system_prompt() -> str:
    return f"{_ifca_system()}\n\n{_DETAILS_WRAPPER}\n\n{_DATA}"


def _ifca_system() -> str:
    return _environment().from_string(_read("prompt-system.jinja")).render()


def _defaults(item: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {**dict.fromkeys(keys, ""), **item}


def questions(section: str, name: str) -> str:
    entry = questionnaire()[section][name]
    items = [
        _defaults(q, ("question", "guidance", "format", "if_multiples", "if_missing"))
        for q in entry["questions"]
    ]
    values = {
        "name": entry["name"],
        "group": section,
        "description": entry.get("description", ""),
        "questions": items,
    }
    return _environment().from_string(_read("prompt-query.jinja")).render(section=values).strip()


# The made-up values of the examples in the prompts. A model that copies them has drafted nothing,
# so hostile.Guard refuses any answer that holds one, whatever its length.
EXAMPLE_VALUE = "Label: content"
EXAMPLE_QUOTE = "words copied from the paper"
EXAMPLES = (EXAMPLE_VALUE, "**Label**: content", EXAMPLE_QUOTE)
# A placeholder of the questionnaire's answer formats, such as [Name] or [Yes/No].
PLACEHOLDER = re.compile(r"\[[A-Za-z][A-Za-z/ ,()-]{1,40}\]")


@lru_cache(maxsize=1)
def refused_examples() -> tuple[str, ...]:
    """EXAMPLES and the placeholders of the questionnaire and prompts, for hostile.Guard.

    A small model may copy an answer format, such as "Data Source Name: [Name]", in place of an
    answer. The placeholders are read from the vendored files, so they follow them.
    """
    found: set[str] = set()
    for name in ("dome-questionnaire.yml", "prompt-system.jinja", "prompt-query.jinja"):
        found.update(PLACEHOLDER.findall(_read(name)))
    return EXAMPLES + tuple(sorted(found))


def _example(section: str) -> str:
    return '{"answers": {\n' + rows([f"{section}/{name}" for name in SECTIONS[section]]) + "\n}}"


@lru_cache(maxsize=8)
def section_task(section: str) -> str:
    blocks = [f'### Field "{section}/{n}"\n\n{questions(section, n)}' for n in SECTIONS[section]]
    return promptfiles.render(
        "shared/section.jinja",
        label=SECTION_LABELS[section],
        questions="\n\n".join(blocks),
        example=_example(section),
    )


_EXAMPLES = {
    kind: json.dumps(value, ensure_ascii=False)
    for kind, value in promptfiles.load("details/examples.json").items()
}


def _detail_line(detail: Detail) -> str:
    words = f"{detail.label.rstrip('.')}. {detail.help}".strip()
    return f'* "{detail.name}" ({detail.type}) {words}'


@lru_cache(maxsize=8)
def details_task(section: str) -> str:
    details = schema().section(section)
    rows = [
        f'  "{d.name}": {{"value": {_EXAMPLES[d.type]}, "quote": "words copied from the paper", '
        '"page": 3, "document": 0}'
        for d in details
    ]
    return promptfiles.render(
        "details/section.jinja",
        label=SECTION_LABELS[section],
        details="\n".join(map(_detail_line, details)),
        example='{"details": {\n' + ",\n".join(rows) + "\n}}",
    )


def details_schema(section: str) -> dict[str, Any]:
    def value(detail: Detail) -> dict[str, Any]:
        if detail.type.endswith("_list"):
            return {"type": "array", "items": {"type": "string"}}
        if detail.type == "yes_no":
            return {"type": "string", "enum": list(schema().limits["yes_no"]["values"])}
        return {"type": "string"}

    names = {d.name: object_schema({"value": value(d), **PLACE}) for d in schema().section(section)}
    return object_schema({"details": object_schema(names)})


def preprocessing(strict: bool = False) -> str:
    """The IFCA question whether the paper uses machine learning.

    The strict rule turns away reviews and papers that only mention machine learning. It suits a
    large model; on a small one it also turned away about 1 in 24 real papers, so it is left out.
    """
    text = _read("prompt-preprocessing.jinja").strip()
    return f"{text} {_STRICT_GATE}" if strict else text


@lru_cache(maxsize=2)
def gate_task(strict: bool = False) -> str:
    # The IFCA words ask for a bare True or False. JSON is asked for after them.
    return f"{preprocessing(strict)}\n\n{_GATE}"


def object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


# A field value is a list of lines, which the parser joins.
LINES = {"type": "array", "items": {"type": "string"}}

PLACE = {
    "quote": {"type": "string"},
    "page": {"type": "integer"},
    "document": {"type": "integer"},
}


def gate_schema() -> dict[str, Any]:
    return object_schema({"isMachineLearning": {"type": "boolean"}, "reason": {"type": "string"}})


def section_schema(section: str) -> dict[str, Any]:
    # No nullable types: some providers limit how many a schema may hold.
    answer = object_schema({"value": LINES, **PLACE})
    return object_schema(
        {"answers": object_schema({f"{section}/{n}": answer for n in SECTIONS[section]})}
    )


def paper_block(documents: list[list[str]], title: str | None, *, pages: bool) -> str:
    """The paper between two markers. The marker is random, so the paper cannot close it."""
    mark = f"PAPER DATA {secrets.token_hex(8)}"
    parts = [f"=== BEGIN {mark} ==="]
    if title:
        parts.append(f"Title given by the person: {' '.join(title.split())}")
    for number, texts in enumerate(documents):
        kind = "the paper" if number == 0 else "supplementary material"
        parts.append(f"[Document {number}: {kind}]")
        for index, text in enumerate(texts):
            if pages:
                parts.append(f"[Page {index + 1}]")
            parts.append(text)
    parts.append(f"=== END {mark} ===")
    return "\n".join(parts)


__all__ = [
    "NULL_TEXT",
    "PLACE",
    "RETRY_LINE",
    "details_schema",
    "details_system_prompt",
    "details_task",
    "gate_schema",
    "gate_task",
    "object_schema",
    "paper_block",
    "preprocessing",
    "questionnaire",
    "questions",
    "section_schema",
    "section_task",
    "system_prompt",
]
