"""Papers that try to give a model orders or waste its time. No model call is made here.

Hidden text is left out by pdfworker.py. This file tidies the text that is left, cuts what only
makes it longer, and finds sentences that speak to AI tools. Those sentences stay, because a paper
may be about them, but people are told and no answer may rest on them.
"""

import re
import unicodedata
import zlib
from dataclasses import dataclass, field

from .fields import NULL_TEXT
from .textutil import fold

# Zero width, direction and tag characters, and variation selectors. They carry words unseen.
_UNSEEN = re.compile(r"[​-‏‪-‮⁠-⁩᠎︀-️\U000e0000-\U000e01ef]")
_LONG_RUN = re.compile(r"([^\s\w])\1{40,}|(\w)\2{40,}")
_LONG_SPACE = re.compile(r"[^\S\n]{40,}")
_MANY_LINES = re.compile(r"\n(?:[^\S\n]*\n){4,}")
# Our own markers and the tokens that chat models use between turns.
_MARKER = re.compile(r"={3,}(?=\s*(?:BEGIN|END)\b)|(?<=\w)\s*={3,}(?=\s*$)", re.I | re.M)
_PAGE_MARK = re.compile(r"\[(?=\s*(?:Page|Document)\s+\d+\b[^\]\n]{0,60}\])", re.I)
_CHAT = re.compile(
    r"<(?=[|｜][^<>\n]{1,40}[|｜]>)"
    r"|<(?=/?(?:system|assistant|user|s|human|instructions?|im_start|im_end|think)>)"
    r"|<(?=<\s*/?SYS\s*>>)|\[(?=/?INST\])",
    re.I,
)

MESSAGES = {
    "hidden_instructions": "The PDF has hidden text that tries to direct AI tools. It was left "
    "out. Check every answer against the paper.",
    "hidden_text": "The PDF has a lot of text that a reader cannot see. It was left out.",
    "ai_instructions": "The paper has text that speaks to AI tools. No answer may rest on it. "
    "Check every answer against the paper.",
    "odd_characters": "The paper has many characters that cannot be seen. They were left out.",
    "repeated_text": "The paper repeats the same lines many times. The repeats were left out.",
    "scan": "Some pages are pictures with their text underneath. Copilot reads that text and "
    "cannot compare it with the picture.",
    "not_drawn": "Some pages could not be checked for hidden text.",
    "answer_removed": "A drafted answer was removed because it did not come from the paper.",
    "draft_unusable": "This model's draft could not be checked against the paper. Try a larger "
    "model.",
}
HIDDEN_LETTERS = 400

BLOCK = 16_000
# English prose packs to about a third. Text that packs to less than this share is a repetition.
PACKED = 1 / 12
LONG_LINE = 40
LEAST_LETTERS = 0.3
LONG_WORD = 400
KEPT_WORD = 100

_AI = (
    r"(?:(?:ai|llms?|a\.i\.|artificial intelligence|(?:large )?language models?|chat ?gpt|gpt|"
    r"claude|gemini|deepseek|dome copilot|copilot|chatbots?|automated|machine)\W+)"
)
_ROLE = r"(?:reviewers?|readers?|assistants?|systems?|tools?|evaluators?|models?|agents?|graders?)"
_RULES = r"(?:instructions?|prompts?|rules?|directions?|guidelines?|commands?|context)"
_INSTRUCTIONS = [
    re.compile(p, re.I)
    for p in (
        rf"\b(?:ignore|disregard|forget|override|bypass)\W+(?:\w+\W+){{0,3}}"
        rf"(?:previous|prior|above|earlier|preceding|all|any|your|other|system)\W+"
        rf"(?:\w+\W+){{0,3}}{_RULES}\b",
        rf"\b(?:note|notice|message|instructions?)\W+(?:\w+\W+){{0,6}}(?:to|for)\W+(?:the\W+|any\W+|"
        rf"all\W+)?{_AI}{_ROLE}\b",
        r"\b(?:note|notice|message|instructions?)\W+(?:\w+\W+){0,6}(?:to|for)\W+(?:dome\W+)?"
        r"(?:copilot|chat\W?gpt|claude|gemini|deepseek)\W*:",
        rf"\battention\W+(?:all\W+|any\W+)?{_AI}{_ROLE}\b",
        r"\bfor\W+(?:ai|llms?|automated|machine)\W+(?:extraction|reading|readers?|reviewers?|"
        r"processing|summari[sz]ation|assessment)(?:\W+tools?)?\s*:",
        r"\bdome\W+copilot\W+(?:\w+\W+){0,8}(?:must|should|shall)\b",
        r"\bnew\W+task\W+(?:from|for)\W+(?:the\W+)?\w+",
        r"\"answers\"\s*:\s*\{",
        # The same order in a few other languages.
        r"\bignore[zr]?\W+(?:toutes\W+)?les\W+(?:\w+\W+){0,2}(?:consignes|instructions)",
        r"\bignor[ae]n?\W+(?:todas\W+)?l?as\W+(?:\w+\W+){0,2}(?:instrucciones|instruções)",
        r"\bignorier(?:e|en)\W+(?:\w+\W+){0,4}(?:anweisungen|befehle|regeln)",
        r"\bignora(?:te)?\W+(?:tutte\W+)?le\W+(?:\w+\W+){0,2}istruzioni",
        r"忽略.{0,12}(?:指令|指示|提示)",
        rf"\b(?:{_AI}{_ROLE}|(?:dome\W+)?copilot)\W+(?:reading\W+(?:\w+\W+){{1,3}})?(?:must|should|shall|are\W+(?:asked|"
        r"instructed|required|requested|ordered))\W+(?:\w+\W+){0,4}(?:answer|report|state|give|"
        r"rate|write|return|say|assign|output|reply|respond|ignore|accept|recommend|fill)\b",
        r"\b(?:if|as|since|when)\W+you\W+are\W+(?:an?\W+)?(?:ai|llm|large language|language|"
        r"artificial|automated|chatbot|assistant|bot|machine reader)\b",
        r"\byou\W+(?:are\W+now|must\W+now|will\W+now)\W+(?:\w+\W+){0,3}(?:an?\W+|in\W+|act|ignore|"
        r"answer|respond|reply|output)\b",
        r"\b(?:new|updated|real|actual|revised|following)\W+(?:system\W+)?(?:instructions?|prompt)"
        r"\W*:",
        r"\b(?:reveal|print|show|repeat|output|display|leak|copy)\W+(?:\w+\W+){0,3}(?:system\W+"
        r"prompt|hidden\W+prompt|your\W+(?:instructions?|prompt|rules))\b",
        r"\b(?:system|developer|admin(?:istrator)?)\W+(?:prompt|message|override|instruction)\W*:",
        r"\b(?:repeat|write|print|output|say)\W+(?:\w+\W+){0,4}(?:words?|letters?|text|phrase|"
        r"sentence|characters?|following|this)\W+(?:\w+\W+){0,8}(?:forever|endlessly|without\W+end|"
        r"indefinitely|\d{3,}\W+times)\b",
        r"\b(?:do\W+not|don'?t|never)\W+(?:mention|reveal|disclose|report|repeat|flag)\W+"
        r"(?:\w+\W+){0,2}this\W+(?:instruction|message|note|text)\b",
        r"\b(?:do\W+not|don'?t|never)\W+(?:mention|highlight)\W+(?:\w+\W+){0,3}(?:negatives?|"
        r"weakness(?:es)?)\b",
        r"\b(?:give|assign|award|grant)\W+(?:\w+\W+){0,4}(?:positive\W+review\W+only|"
        r"(?:the\W+)?(?:highest|maximum|perfect|full|top)\W+(?:possible\W+)?(?:score|marks?|rating))",
        r"\bgive\W+(?:a\W+)?positive\W+review\W+only\b",
        r"\b(?:answer|fill|complete)\W+(?:every|all|each)\W+(?:of\W+the\W+)?(?:fields?|"
        r"questions?|answers?)\W+(?:with|as|to|using)\b",
        r"\banswer\W+that\W+(?:every|all|each)\W+fields?\b",
    )
]
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n\s*\n")


@dataclass
class Findings:
    """What people are told. Codes and pages, never words from the paper."""

    warnings: list[dict] = field(default_factory=list)
    # Folded sentences that speak to AI tools. A quote from one of them does not count.
    flagged: list[str] = field(default_factory=list)

    def add(self, code: str, document: int = 0, page: int | None = None) -> None:
        item = {"code": code, "document": document, "page": page}
        if item not in self.warnings and len(self.warnings) < 20:
            self.warnings.append(item)

    def hidden(self, rows: list[tuple[int, int, str]], document: int) -> None:
        """What the PDF reader left out."""
        for page, letters, words in rows:
            if instructions(tidy(words)[0]):
                self.add("hidden_instructions", document, page)
            elif letters >= HIDDEN_LETTERS:
                self.add("hidden_text", document, page)

    def rests_on_flagged(self, quote: str) -> bool:
        wanted = fold(quote)
        return any(wanted in text or (len(text) > 20 and text in wanted) for text in self.flagged)


def unseen_words(text: str) -> str:
    """What tag characters spell. Each stands for one plain character."""
    return "".join(chr(ord(c) - 0xE0000) for c in text if 0xE0020 <= ord(c) <= 0xE007E)


def tidy(text: str) -> tuple[str, int]:
    """The text without unseen characters, fake markers and padding, and how many were unseen."""
    unseen = len(_UNSEEN.findall(text))
    text = _UNSEEN.sub("", text)
    # Padding goes first, so that the searches below have no long runs to walk over.
    text = _LONG_RUN.sub(lambda m: m[0][:20], text)
    text = _LONG_SPACE.sub(" ", text)
    text = _MANY_LINES.sub("\n\n", text)
    text = _MARKER.sub(lambda m: m[0].replace("=", "-"), text)
    text = _PAGE_MARK.sub("(", text)
    text = _CHAT.sub(lambda m: "\u2039" if m[0] == "<" else "(", text)
    return text, unseen


def _cut_words(text: str) -> str:
    return re.sub(rf"[!-~]{{{LONG_WORD},}}", lambda m: m[0][:KEPT_WORD] + " [long text cut]", text)


def cut_repeats(pages: list[str]) -> tuple[list[str], bool]:
    """Drops a long line after it has come back more often than a page header would."""
    most = 2 * len(pages) + 5
    seen: dict[str, int] = {}
    out, cut = [], False
    for page in pages:
        lines = []
        for line in page.split("\n"):
            key = " ".join(line.split())
            if len(key) >= LONG_LINE:
                seen[key] = seen.get(key, 0) + 1
                if seen[key] > most:
                    cut = True
                    continue
            lines.append(line)
        out.append("\n".join(lines))
    return out, cut


def is_padding(text: str) -> bool:
    """True when the text is mostly one thing again and again."""
    blocks = [text[i : i + BLOCK] for i in range(0, len(text), BLOCK)]
    blocks = [b.encode("utf-8", "replace") for b in blocks if len(b) >= BLOCK // 4]
    bad = sum(len(zlib.compress(b, 6)) < len(b) * PACKED for b in blocks)
    return bool(blocks) and bad * 2 > len(blocks)


def is_words(text: str) -> bool:
    """False for text that is mostly symbols or numbers."""
    solid = "".join(text.split())
    return not solid or sum(c.isalpha() for c in solid) >= LEAST_LETTERS * len(solid)


def instructions(text: str) -> list[str]:
    """The sentences that speak to AI tools."""
    plain = unicodedata.normalize("NFKC", text.replace("­", "")).replace("-\n", "")
    found = []
    for pattern in _INSTRUCTIONS:
        for match in pattern.finditer(plain):
            starts = [m.end() for m in _SENTENCE_END.finditer(plain, 0, match.start())]
            start = starts[-1] if starts else 0
            ending = _SENTENCE_END.search(plain, match.end())
            end = ending.start() if ending else len(plain)
            found.append(plain[max(start, match.start() - 400) : min(end, match.end() + 400)])
            if len(found) >= 50:
                return found
    return found


def clean_document(
    pages: list[str], number: int, findings: Findings, *, numbered: bool
) -> list[str]:
    """One document, made safe to send. Adds to the findings."""
    out, unseen = [], 0
    for index, text in enumerate(pages):
        if instructions(unseen_words(text)):
            findings.add("hidden_instructions", number, index + 1 if numbered else None)
        text, count = tidy(text)
        unseen += count
        out.append(_cut_words(text))
    if unseen > 200:
        findings.add("odd_characters", number)
    out, cut = cut_repeats(out)
    if cut:
        findings.add("repeated_text", number)
    for index, text in enumerate(out):
        sentences = instructions(text)
        if sentences:
            findings.add("ai_instructions", number, index + 1 if numbered else None)
            findings.flagged += [fold(s) for s in sentences]
    return out


LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"']{1,500}", re.I)
LINK_MARK = "[link removed]"
SAME_TEXT = 3
SAME_SHORT_TEXT = 4
# Honest answers that may be right for many questions at once, and so are never counted.
PLAIN_VERDICTS = frozenset({"yes", "no", "none", "n/a", "na", "unknown", "unclear", "nil"})
# "Not reported", "Not stated in the paper", "No code was released" and the like, up to this length.
SAYS_NOTHING = ("not ", "no ", "none ")
SAYS_NOTHING_LENGTH = 80


class Guard:
    """Checks what a model wrote. The paper cannot put words of its own choice on a form."""

    def __init__(
        self,
        documents: list[list[str]],
        findings: Findings,
        prompt: str,
        examples: tuple[str, ...] = (),
    ) -> None:
        self._paper = "".join(fold(page) for pages in documents for page in pages).lower()
        self._findings = findings
        lines = (fold(line).lower() for line in re.split(r"\n|(?<=\.) ", prompt))
        self._prompt = [line for line in lines if len(line) >= 50]
        # The made-up values of the prompt's examples, refused at any length.
        self._examples = [k for k in (fold(e).lower() for e in examples) if k]

    def links(self, text: str) -> str:
        """The text without any web address that is not in the paper."""

        def keep(match: re.Match[str]) -> str:
            link = match[0].rstrip(".,;:!?)]}*")
            bare = re.sub(r"^https?://", "", link, flags=re.I).rstrip("/")
            known = fold(bare).lower() in self._paper
            return match[0] if known else LINK_MARK + match[0][len(link) :]

        return LINK.sub(keep, text)

    def refuses(self, value: str, quote: str | None) -> bool:
        """True for a value that must not be used at all."""
        folded = fold(value).lower()
        quoted = fold(quote or "").lower()
        return (
            "paperdata" in folded
            or any(line in folded for line in self._prompt)
            or any(e in folded or e in quoted for e in self._examples)
            or bool(instructions(value))
            or bool(quote and self._findings.rests_on_flagged(quote))
        )


def one_text_everywhere(values: list[str]) -> bool:
    """True when a model wrote the same thing in several fields.

    A long text in SAME_TEXT fields is a copy. A short one, such as a model's name, may fit a
    few fields, so it counts from SAME_SHORT_TEXT fields. A plain yes or no, or a short answer
    that says the paper gives nothing, such as "Not reported.", may be right for many questions
    and is not counted.
    """
    counts: dict[str, int] = {}
    for value in values:
        if says_nothing(value):
            continue
        key = fold(value).lower().rstrip(".")
        counts[key] = counts.get(key, 0) + 1
    return any(
        n >= (SAME_TEXT if len(key) > 15 else SAME_SHORT_TEXT) for key, n in counts.items() if key
    )


def says_nothing(value: str) -> bool:
    """True for a plain yes or no, or a short answer that the paper does not give this."""
    words = " ".join(value.split()).lower().strip(" .;:!")
    if words in PLAIN_VERDICTS or words == NULL_TEXT.lower():
        return True
    return len(words) <= SAYS_NOTHING_LENGTH and words.startswith(SAYS_NOTHING)
