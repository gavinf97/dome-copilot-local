"""Passages of a paper for the short context mode, and the ones closest to a question.

The text is cut on paragraph and heading lines into passages of about 4,000 characters (about
1,000 tokens), with about 800 in common between neighbours. A question finds passages by meaning,
with the vectors of an embedding model, and by its exact words, with BM25. The two rankings are
joined by reciprocal rank fusion. Passages and vectors stay in memory and go when the run ends.
"""

import math
import re
from array import array
from collections import Counter
from dataclasses import dataclass
from operator import mul

from . import promptfiles

# These settings belong to the short context mode, prompts/short-context/settings.json.
_SETTINGS = promptfiles.settings("short-context")
PASSAGE = _SETTINGS["passage"]
OVERLAP = _SETTINGS["overlap"]
# Pieces are no longer than this, so that neighbours can share text.
PIECE = _SETTINGS["piece"]
# Five passages a question, as DOME Copilot v1 (LlamaIndex, similarity_top_k=5).
TOP = _SETTINGS["top"]
# How far down the ranking search_fill looks for passages that fit.
FILL_LOOK = _SETTINGS["fill_look"]
FUSION = _SETTINGS["fusion"]
BM25_K1 = _SETTINGS["bm25_k1"]
BM25_B = _SETTINGS["bm25_b"]
# Qwen3 embedding models are trained with an instruction before each query, and none before the
# passages.
QUERY_PREFIX: str = _SETTINGS["query_prefix"]

_WORD = re.compile(r"[^\W_]+")
_STOP = frozenset(
    re.findall(
        r"\w+",
        "a an and are as at be been by can for from has have how in is it its of on or that the "
        "their this to was were what which with",
    )
)
_PARAGRAPH = re.compile(r"\n[^\S\n]*\n")
_HEADING = re.compile(r"(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+)?[A-Z][^\n]{1,78}")


@dataclass(frozen=True)
class Piece:
    """Text from one page. `heading` is true when it starts with a heading line."""

    page: int | None
    text: str
    heading: bool


@dataclass(frozen=True)
class Passage:
    """Pieces `start` to `end` (not included) of one document."""

    document: int
    start: int
    end: int


def words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def _is_heading(line: str) -> bool:
    """A short line such as "2.1 Data sets" or "Methods", with no full stop or comma at its end."""
    line = line.strip()
    return (
        bool(_HEADING.fullmatch(line))
        and len(line.split()) <= 10
        and not line.endswith((".", ",", ";", ":"))
    )


def _cut(text: str, most: int) -> list[str]:
    """Parts of at most `most` characters, cut after a sentence where one ends, else at a space."""
    out = []
    while len(text) > most:
        window = text[:most]
        cut = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
        if cut < most // 2:
            cut = window.rfind(" ")
        if cut < most // 2:
            cut = most - 1
        out.append(text[: cut + 1].strip())
        text = text[cut + 1 :].lstrip()
    if text.strip():
        out.append(text.strip())
    return out


def pieces(pages: list[str], *, numbered: bool) -> list[Piece]:
    """The text of one document in pieces that start at paragraphs and headings."""
    out: list[Piece] = []
    for index, page in enumerate(pages):
        number = index + 1 if numbered else None
        for paragraph in _PARAGRAPH.split(page):
            lines: list[str] = []
            heading, size = False, 0
            for raw in paragraph.split("\n"):
                for line in _cut(raw.strip(), PIECE):
                    starts = _is_heading(line)
                    if lines and (starts or size + len(line) > PIECE):
                        out.append(Piece(number, "\n".join(lines), heading))
                        lines, size = [], 0
                    if not lines:
                        heading = starts
                    lines.append(line)
                    size += len(line) + 1
            if lines:
                out.append(Piece(number, "\n".join(lines), heading))
    return out


def passages(parts: list[Piece], document: int) -> list[Passage]:
    """Passages of about PASSAGE characters, each sharing about OVERLAP with the one before.

    A passage ends before a heading once it is half full, so that the section starts the next one.
    """
    out: list[Passage] = []
    start, count = 0, len(parts)
    while start < count:
        end, size = start, 0
        while end < count:
            length = len(parts[end].text) + 1
            if end > start and size + length > PASSAGE:
                break
            if end > start and parts[end].heading and size >= PASSAGE // 2:
                break
            size += length
            end += 1
        out.append(Passage(document, start, end))
        if end >= count:
            break
        if parts[end].heading:
            # A new section shares nothing with the one before.
            start = end
            continue
        back, shared = end, 0
        while back - 1 > start and shared + len(parts[back - 1].text) + 1 <= OVERLAP:
            back -= 1
            shared += len(parts[back].text) + 1
        start = back
    return out


def fuse(rankings: list[list[int]], k: int = FUSION) -> list[int]:
    """Reciprocal rank fusion. Ties keep the order of the paper."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=lambda item: (-scores[item], item))


def merge(found: list[Passage]) -> list[Passage]:
    """In the order of the paper, with passages that overlap or touch joined into one."""
    out: list[Passage] = []
    for passage in sorted(found, key=lambda p: (p.document, p.start, p.end)):
        last = out[-1] if out else None
        if last and last.document == passage.document and passage.start <= last.end:
            out[-1] = Passage(last.document, last.start, max(last.end, passage.end))
        else:
            out.append(passage)
    return out


def _ranked(scores: list[float], *, found_only: bool = False) -> list[int]:
    """Best first. With `found_only`, a passage that scored nothing is left out."""
    kept = [i for i, s in enumerate(scores) if s > 0 or not found_only]
    return sorted(kept, key=lambda i: (-scores[i], i))


def _unit(vector: list[float]) -> array:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array("d", (x / norm for x in vector))


class Index:
    """The passages of all documents of one run, with their words and, once given, vectors."""

    def __init__(self, documents: list[list[str]], *, numbered: bool) -> None:
        self._parts = [pieces(pages, numbered=numbered) for pages in documents]
        self.passages = [p for d, parts in enumerate(self._parts) for p in passages(parts, d)]
        self._terms = [Counter(words(self.text(p))) for p in self.passages]
        self._lengths = [sum(t.values()) for t in self._terms]
        self._average = sum(self._lengths) / len(self._lengths) if self._lengths else 0.0
        self._df: Counter[str] = Counter()
        for terms in self._terms:
            self._df.update(terms.keys())
        self._vectors: list[array] = []

    def text(self, passage: Passage) -> str:
        return "\n".join(p.text for p in self._parts[passage.document][passage.start : passage.end])

    def add_vectors(self, vectors: list[list[float]]) -> None:
        """One vector for each passage, in order. Without them only words are used."""
        if len(vectors) != len(self.passages):
            raise ValueError("one vector for each passage")
        self._vectors = [_unit(v) for v in vectors]

    @property
    def has_vectors(self) -> bool:
        return bool(self._vectors)

    def bm25(self, query: str) -> list[float]:
        total = len(self.passages)
        wanted = set(words(query))
        scores = []
        for terms, length in zip(self._terms, self._lengths, strict=True):
            score = 0.0
            for word in wanted:
                count = terms.get(word, 0)
                if not count:
                    continue
                df = self._df[word]
                idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
                scale = 1 - BM25_B + BM25_B * length / (self._average or 1.0)
                score += idf * count * (BM25_K1 + 1) / (count + BM25_K1 * scale)
            scores.append(score)
        return scores

    def cosine(self, vector: list[float]) -> list[float]:
        query = _unit(vector)
        if self._vectors and len(query) != len(self._vectors[0]):
            raise ValueError("the query vector has another size")
        return [sum(map(mul, query, v)) for v in self._vectors]

    def search(
        self, query: str, vector: list[float] | None = None, top: int = TOP
    ) -> list[Passage]:
        """The `top` closest passages, joined where they overlap, in the order of the paper."""
        rankings = [_ranked(self.bm25(query), found_only=True)]
        if vector is not None and self._vectors:
            rankings.insert(0, _ranked(self.cosine(vector)))
        best = fuse(rankings)[:top]
        return merge([self.passages[i] for i in best])

    def search_fill(
        self, query: str, vector: list[float] | None, room: int, most: int = 8
    ) -> list[Passage]:
        """The closest passages, best first, while their text stays within `room` characters.

        At most `most`, joined where they overlap, in the order of the paper. A passage too long
        for what is left is skipped, so a shorter one further down may still fit.
        """
        rankings = [_ranked(self.bm25(query), found_only=True)]
        if vector is not None and self._vectors:
            rankings.insert(0, _ranked(self.cosine(vector)))
        chosen: list[int] = []
        for i in fuse(rankings)[:FILL_LOOK]:
            trial = merge([self.passages[j] for j in [*chosen, i]])
            if len(self.render(trial)) <= room:
                chosen.append(i)
            if len(chosen) >= most:
                break
        if not chosen:
            # Not even one fits: the best one is read, and render cuts it to the room.
            return self.search(query, vector, 1)
        return merge([self.passages[j] for j in chosen])

    def render(self, found: list[Passage], most: int | None = None) -> str:
        """The passages as the model reads them, with document and page markers.

        With `most`, passages are added in order while the text stays within that many characters.
        """
        blocks: list[str] = []
        size = 0
        for number, passage in enumerate(found, 1):
            kind = "the paper" if passage.document == 0 else "supplementary material"
            lines = [f"[Passage {number}]", f"[Document {passage.document}: {kind}]"]
            page = None
            for part in self._parts[passage.document][passage.start : passage.end]:
                if part.page is not None and part.page != page:
                    lines.append(f"[Page {part.page}]")
                    page = part.page
                lines.append(part.text)
            block = "\n".join(lines)
            if most is not None and blocks and size + len(block) > most:
                break
            blocks.append(block)
            size += len(block) + 2
        return "\n\n".join(blocks)
