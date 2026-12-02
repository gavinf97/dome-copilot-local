"""Strict reading of drafted details. A value that the paper does not bear out is left out."""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from . import licences
from .details import Detail, Schema
from .parse import BadOutput, load_object, location, says_nothing
from .textutil import clean

Value = str | int | list[str]

YES_NO = ("yes", "no", "not_reported", "not_applicable")
_SAYS_NOTHING = frozenset(
    {
        "",
        "-",
        "na",
        "n/a",
        "nil",
        "none",
        "none reported",
        "none stated",
        "not applicable",
        "not available",
        "not enough information is available",
        "not given",
        "not mentioned",
        "not provided",
        "not reported",
        "not specified",
        "not stated",
        "not_applicable",
        "not_reported",
        "null",
        "unclear",
        "unknown",
        "unspecified",
        # The examples in the prompt, in case they come back.
        "a short phrase",
        "another",
        "one thing",
    }
)
_SCALE = {"thousand": 10**3, "k": 10**3, "million": 10**6, "m": 10**6, "billion": 10**9, "b": 10**9}
_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve".split()  # noqa: SIM905
)
# Digits with or without groups of three, then an optional fraction and scale.
_NUMBER = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[,\s   ]\d{3}){1,6}|\d{1,18})"
    r"(\.\d{1,40})?(?![\d])\s?(thousand|million|billion|[kKMB](?![A-Za-z]))?"
)
_PLAIN = re.compile(r"\d{1,16}|\d{1,3}(?:,\d{3}){1,5}")
_WORD_NUMBER = re.compile(r"\b(?:" + "|".join(_WORDS) + r")\b", re.IGNORECASE)
_URL = re.compile(
    r"(?<![\w@.-])(?:https?://)?(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}"
    r"(?::\d{1,5})?(?:[/?#][^\s<>\"'\\^`{|}]{0,500})?",
    re.IGNORECASE,
)
_URL_TAIL = re.compile(r"[^\s<>\"'\\^`{|}]{1,200}")


@dataclass(frozen=True)
class Draft:
    detail: Detail
    raw: Any
    quote: str | None
    page: int | None
    document: int


def read_section(text: str, schema: Schema, name: str) -> list[Draft]:
    """What the model sent for the details of one section. Nothing else is kept."""
    data = load_object(text)
    inner = data.get("details")
    source = inner if isinstance(inner, dict) else data
    wanted = schema.section(name)
    if not any(isinstance(source.get(d.name), dict) for d in wanted):
        raise BadOutput
    drafts = []
    for detail in wanted:
        item = source.get(detail.name)
        if isinstance(item, dict):
            quote, page, document = location(item)
            drafts.append(Draft(detail, item.get("value"), quote, page, document))
    return drafts


def numbers_in(text: str) -> set[int]:
    """Whole numbers the text states, in digits or as a small word."""
    found: set[int] = set()
    for match in _NUMBER.finditer(text):
        digits = re.sub(r"\D", "", match[1])
        scale = _SCALE.get((match[3] or "").lower(), 1)
        fraction = match[2] or ""
        scaled = int(digits + fraction[1:]) * scale
        unit = 10 ** len(fraction[1:])
        if scaled % unit == 0 and (scale > 1 or not fraction.strip(".0")):
            found.add(scaled // unit)
        if not fraction and scale == 1 and re.search(r"[\s   ]", match[1]):
            # "12 345" may be one number or two side by side.
            found.update(int(p) for p in re.split(r"[,\s   ]", match[1]))
    found.update(_WORDS.index(m[0].lower()) for m in _WORD_NUMBER.finditer(text))
    return found


def _trim(url: str) -> str:
    while url:
        last = url[-1]
        unmatched = (last == ")" and url.count("(") < url.count(")")) or (
            last == "]" and url.count("[") < url.count("]")
        )
        if last not in ".,;:!?*" and not unmatched:
            break
        url = url[:-1]
    return url


def _key(url: str) -> str:
    return re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE).rstrip("/").lower()


def urls_in(text: str) -> dict[str, str]:
    """Web addresses the text holds, keyed for comparison. A wrapped line is also read joined."""
    found: dict[str, str] = {}

    def add(candidate: str) -> None:
        candidate = _trim(candidate)
        key = _key(candidate)
        if key and (key not in found or not found[key].lower().startswith("http")):
            found[key] = candidate

    for match in _URL.finditer(text):
        candidate, end = match[0], match.end()
        add(candidate)
        for _ in range(3):
            if text[end : end + 1] != "\n":
                break
            tail = _URL_TAIL.match(text, end + 1)
            if tail is None:
                break
            # PDFium shows a hyphen at a line end even where the address has none.
            if candidate.endswith("-"):
                add(candidate[:-1] + tail[0])
            candidate, end = candidate + tail[0], tail.end()
            add(candidate)
    return found


def safe_url(url: str, longest: int) -> str | None:
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = f"https://{url}"
    if len(url) > longest or not url.isascii() or not url.isprintable():
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or parts.username or "@" in parts.netloc:
        return None
    if port == 0 or not re.fullmatch(r"(?:[a-z0-9-]{1,63}\.){1,8}[a-z]{2,24}", host):
        return None
    return url


class Evidence:
    """What the paper itself states. Values are checked against it."""

    def __init__(self, documents: list[list[str]]) -> None:
        self._documents = documents
        self._urls: dict[str, str] = {}
        for pages in documents:
            for page in pages:
                for key, url in urls_in(page).items():
                    if key not in self._urls or url.lower().startswith("http"):
                        self._urls[key] = url
        self._licences = licences.stated_in("\n".join(p for d in documents for p in d))

    def url(self, value: str, longest: int) -> str | None:
        """The address as the paper writes it, or None."""
        found = self._urls.get(_key(_trim(value)))
        return safe_url(found, longest) if found else None

    def licence(self, value: str) -> list[str]:
        return sorted(licences.ids_of(value) & self._licences)

    def states_number(self, number: int, quote: str, document: int, page: int) -> bool:
        """The number is in the quote and on the page where the quote was found."""
        pages = self._documents[document][page - 1 : page + 1]
        return number in numbers_in(quote) and any(number in numbers_in(p) for p in pages)


def _is_empty(text: str) -> bool:
    return text.rstrip(".").lower() in _SAYS_NOTHING or says_nothing(text)


def _items(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split("\n")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw[:200]:
        if not isinstance(item, str):
            continue
        item = " ".join(clean(item).removeprefix("- ").split())
        if not _is_empty(item) and item not in out:
            out.append(item)
    return out


def _integer(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and _PLAIN.fullmatch(raw.strip()):
        return int(raw.strip().replace(",", ""))
    return None


def typed(
    draft: Draft, schema: Schema, evidence: Evidence, place: tuple[int, int] | None
) -> Value | None:
    """The value in its type, or None when the paper does not bear it out."""
    kind, raw = draft.detail.type, draft.raw
    limit = schema.limits[kind]
    if kind == "yes_no":
        if isinstance(raw, bool):
            return "yes" if raw else "no"
        word = raw.strip().lower().replace(" ", "_") if isinstance(raw, str) else ""
        return word if word in YES_NO else None
    if kind == "integer":
        number = _integer(raw)
        if number is None or not limit["minimum"] <= number <= limit["maximum"]:
            return None
        if place is None or draft.quote is None:
            return None
        return number if evidence.states_number(number, draft.quote, *place) else None
    if kind == "text":
        text = clean(raw).strip() if isinstance(raw, str) else ""
        if _is_empty(text) or len(text) > limit["maxLength"]:
            return None
        return text
    items = _items(raw)
    if kind == "url_list":
        found = [evidence.url(i, limit["maxLength"]) for i in items]
    elif kind == "licence_list":
        found = [spdx for i in items for spdx in evidence.licence(i)]
    else:
        found = [i if len(i) <= limit["maxLength"] else None for i in items]
    kept = list(dict.fromkeys(f for f in found if f))[: limit["maxItems"]]
    return kept or None
