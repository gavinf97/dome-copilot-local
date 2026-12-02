"""Reads model output. Keeps only the paths that were asked for and never fills a gap."""

import json
import re
from dataclasses import dataclass
from typing import Any

from .fields import NULL_TEXT, SECTIONS
from .textutil import clean

MAX_VALUE = 5000
MAX_QUOTE = 1000
MAX_REASON = 300
# Far above 21 answers. What is longer is not read, because any host may answer.
MAX_ANSWER = 200_000
_THOUGHT = re.compile(r"\s*<think(?:ing)?>.*?</think(?:ing)?>", re.IGNORECASE | re.DOTALL)
_THOUGHT_END = re.compile(r"</think(?:ing)?>", re.IGNORECASE)


_NULL = re.escape(NULL_TEXT)
# The null text alone, or after a label or two. A label holds no address, and a note in brackets
# after it holds no figure, because either would be something the paper reports.
_NULL_PART = re.compile(
    rf"(?:[-*\u2022]\s*|\d{{1,2}}[.)]\s+)?(?:(?!\S*//)[^:\n]{{1,80}}:\s*){{0,2}}[\"']?{_NULL}[\"']?"
    r"\.?\s*(?:\((?:[^()\d/]{0,200})\)|\[(?:[^\[\]\d/]{0,200})\])?\.?",
    re.IGNORECASE,
)
_HEADING = re.compile(r"(?:[-*\u2022]\s*)?[^:\n]{1,80}:")
_PARTS = re.compile(r"[\n|;]")


def says_nothing(value: str) -> bool:
    """True when every labelled part of a value is the null text."""
    parts = [p.strip() for p in _PARTS.split(re.sub(r"[*_`]", "", value))]
    # Markdown marks are gone, and headings such as "Model A:" say nothing themselves.
    parts = [p for p in parts if p and not _HEADING.fullmatch(p)]
    return bool(parts) and all(_NULL_PART.fullmatch(p) for p in parts)


class BadOutput(Exception):
    """Blank or not the JSON that was asked for."""


@dataclass(frozen=True)
class Answer:
    path: str
    value: str
    quote: str | None
    page: int | None
    document: int


def _after_thoughts(text: str) -> str:
    """Some models write their reasoning first, and some leave out the tag that starts it.

    Only what comes before the object is cut, so a value may hold such a tag.
    """
    at = 0
    while match := _THOUGHT.match(text, at):
        at = match.end()
    text = text[at:]
    if not text.lstrip().startswith(("{", "```")) and (end := _THOUGHT_END.search(text)):
        text = text[end.end() :]
    return text


def load_object(text: str) -> dict[str, Any]:
    if len(text) > MAX_ANSWER:
        raise BadOutput
    text = _after_thoughts(text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise BadOutput
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, RecursionError):
        raise BadOutput from None
    if not isinstance(data, dict):
        raise BadOutput
    return data


def plain(value: Any) -> str:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        value = "\n".join(value)
    if isinstance(value, bool):
        value = "Yes" if value else "No"
    if isinstance(value, int | float):
        value = str(value)
    return clean(value).strip()[:MAX_VALUE].strip() if isinstance(value, str) else ""


def _number(value: Any) -> int | None:
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip()[:6])
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100_000:
        return value
    return None


def location(item: dict[str, Any]) -> tuple[str | None, int | None, int]:
    """The quote, page and document that came with a value."""
    quote = item.get("quote")
    quote = clean(quote).strip() if isinstance(quote, str) else ""
    return (
        quote if quote and len(quote) <= MAX_QUOTE else None,
        _number(item.get("page")) or None,
        _number(item.get("document")) or 0,
    )


def gate(text: str) -> tuple[bool, str]:
    data = load_object(text)
    answer = data.get("isMachineLearning")
    if isinstance(answer, str) and answer.strip().lower() in ("true", "false"):
        answer = answer.strip().lower() == "true"
    if not isinstance(answer, bool):
        raise BadOutput
    reason = " ".join(plain(data.get("reason")).split())[:MAX_REASON]
    return answer, reason


def answer(path: str, item: dict[str, Any]) -> Answer:
    value = plain(item.get("value"))
    if not value or says_nothing(value):
        return Answer(path, NULL_TEXT, None, None, 0)
    return Answer(path, value, *location(item))


def place_of(answer: Answer) -> tuple[str | None, int | None, int]:
    return answer.quote, answer.page, answer.document


def with_value(old: Answer, value: str) -> Answer:
    return Answer(old.path, value, old.quote, old.page, old.document)


def section(text: str, name: str) -> list[Answer]:
    """One answer for each field of the section. A missing field gets the standard null text."""
    data = load_object(text)
    inner = data.get("answers")
    source = inner if isinstance(inner, dict) else data
    paths = [f"{name}/{f}" for f in SECTIONS[name]]
    if not any(isinstance(source.get(p), dict | str) for p in paths):
        raise BadOutput
    answers = []
    for path in paths:
        item = source.get(path)
        if isinstance(item, str):
            item = {"value": item}
        answers.append(answer(path, item if isinstance(item, dict) else {}))
    return answers
