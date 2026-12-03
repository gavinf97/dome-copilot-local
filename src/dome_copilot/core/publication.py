"""Title, authors, year and identifiers of the paper, for an entry that has none yet.

A model proposes them and this code keeps only what is printed on the first pages of the paper,
word for word. Nothing is completed, corrected or guessed. A value that is not there is left out.
"""

import re
from typing import Any

from .textutil import fold

FIELDS = ("title", "authors", "year", "doi", "pmid", "pmcid")
FIRST_PAGES = 2
# Open full text has no pages, so its start stands for them.
FIRST_CHARACTERS = 12_000
MAX_AUTHORS = 400
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>{}|\\^`‹]{2,200}")
_PMID = re.compile(r"\bPMID\s*:?\s*(\d{4,9})\b", re.IGNORECASE)
_PMCID = re.compile(r"\bPMC\d{4,9}\b", re.IGNORECASE)
_REFERENCES = re.compile(r"^\s*(?:references|bibliography|literature cited)\s*$", re.I | re.M)
_OTHER = re.compile(r"et\.?\s+al\b|\band\s+others\b|not enough information", re.I)
_MARKS = re.compile(r"[\d*†‡§¶#,;&\s]+")


def _trim(doi: str) -> str:
    doi = doi.rstrip(".,;:!?'*")
    for opening, closing in ("()", "[]"):
        while doi.endswith(closing) and doi.count(opening) < doi.count(closing):
            doi = doi[:-1].rstrip(".,;:")
    return doi.lower()


def front(documents: list[list[str]], *, pages: bool) -> list[str]:
    """The first pages of the paper, up to its references."""
    if not documents or not documents[0]:
        return []
    texts = documents[0][:FIRST_PAGES] if pages else [documents[0][0][:FIRST_CHARACTERS]]
    out = []
    for text in texts:
        cut = _REFERENCES.search(text)
        out.append(text[: cut.start()] if cut else text)
        if cut:
            break
    return out


def dois(texts: list[str]) -> list[str]:
    found = [_trim(m[0]) for text in texts for m in _DOI.finditer(text)]
    return list(dict.fromkeys(found))


def _page(texts: list[str], wanted: str) -> int | None:
    key = fold(wanted).lower()
    return next((i + 1 for i, text in enumerate(texts) if key in fold(text).lower()), None)


def _title(value: str) -> str | None:
    value = " ".join(value.split()).strip(" .*")
    if not 10 <= len(value) <= 500 or len(value.split()) < 3:
        return None
    return value


def _authors(value: str, texts: list[str]) -> str | None:
    """Every name has to be printed. A list with one name that is not there is left out whole."""
    if _OTHER.search(value):
        return None
    names = [" ".join(n.split()).strip(" .*") for n in re.split(r";|\n", value)]
    names = [n for n in names if n]
    if not names or len(names) > MAX_AUTHORS:
        return None
    plain = _MARKS.sub("", fold("".join(texts))).lower()
    for name in names:
        key = _MARKS.sub("", fold(name)).lower()
        if len(key) < 4 or len(name) > 120 or not any(c.isalpha() for c in name):
            return None
        if key not in plain:
            return None
    return ", ".join(dict.fromkeys(names))


def check(
    proposed: dict[str, Any], documents: list[list[str]], *, pages: bool, newest_year: int
) -> list[dict[str, Any]]:
    """The values that the paper itself prints, with their page."""
    texts = front(documents, pages=pages)
    if not texts:
        return []
    joined = "\n".join(texts)
    given = {k: v.strip() for k, v in proposed.items() if k in FIELDS and isinstance(v, str)}
    kept: dict[str, str] = {}
    title = _title(given.get("title", ""))
    if title and fold(title).lower() in fold(joined).lower():
        kept["title"] = title
    if authors := _authors(given.get("authors", ""), texts):
        kept["authors"] = authors
    year = given.get("year", "")
    in_range = re.fullmatch(r"(?:19|20)\d\d", year) and 1950 <= int(year) <= newest_year + 1
    if in_range and re.search(rf"(?<!\d){year}(?!\d)", joined):
        kept["year"] = year
    printed = dois(texts)
    if (doi := _first_doi(given.get("doi", ""))) in printed and doi:
        kept["doi"] = doi
    elif not given.get("doi") and len(printed) == 1:
        # The one DOI on the first pages. The page still has to confirm that it fits the title.
        kept["doi"] = printed[0]
    if given.get("pmid") and given["pmid"] in {m[1] for m in _PMID.finditer(joined)}:
        kept["pmid"] = given["pmid"]
    pmcid = given.get("pmcid", "").upper()
    if pmcid and pmcid in {m[0].upper() for m in _PMCID.finditer(joined)}:
        kept["pmcid"] = pmcid
    return [
        {"field": name, "value": value, "page": _page(texts, value) if pages else None}
        for name, value in kept.items()
    ]


def _first_doi(text: str) -> str:
    match = _DOI.search(text)
    return _trim(match[0]) if match else ""


MISMATCH = "publication_mismatch"


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", fold(text).lower()).split())


def mismatch(known: dict[str, Any], documents: list[list[str]], *, pages: bool) -> list[str]:
    """Plain warnings when the paper that was looked up may not be the PDF that was added.

    The looked-up DOI has to be among the DOIs on the first pages, and the title has to be
    printed there, both after folding. Nothing is said when the PDF has no readable first pages.
    """
    texts = front(documents, pages=pages)
    if not texts or not "".join(texts).strip():
        return []
    said = []
    doi = _first_doi(str(known.get("doi") or ""))
    if doi and doi not in dois(texts):
        said.append(
            f"The DOI {doi} that was looked up is not printed on the first pages of the PDF, "
            "so check that the PDF is the same paper and correct the DOI on the Finish screen."
        )
    title = _words(str(known.get("title") or ""))
    if title and title not in _words(" ".join(texts)):
        said.append(
            "The title that was looked up is not on the first pages of the PDF, so check that "
            "the PDF is the same paper and correct the title on the Finish screen."
        )
    return said
