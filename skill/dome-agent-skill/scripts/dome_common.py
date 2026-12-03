"""Shared parts of the skill's scripts: the 21 fields, the answers file and the saved texts.

The field list matches DOME schema v1.0.0 and `copilot/fields.py` in DOME Registry v3.
"""

import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_DIR / "references"
SCHEMA_PATH = REFERENCES / "dome-schema-v1.0.0.json"

SECTIONS: dict[str, tuple[str, ...]] = {
    "dataset": ("provenance", "splits", "redundancy", "availability"),
    "optimization": (
        "algorithm",
        "meta",
        "encoding",
        "parameters",
        "features",
        "fitting",
        "regularization",
        "config",
    ),
    "model": ("interpretability", "output", "duration", "availability"),
    "evaluation": ("method", "measure", "comparison", "confidence", "availability"),
}
PATHS: tuple[str, ...] = tuple(f"{s}/{f}" for s, fields in SECTIONS.items() for f in fields)
SECTION_LABELS = {
    "dataset": "Data",
    "optimization": "Optimisation",
    "model": "Model",
    "evaluation": "Evaluation",
}
NULL_TEXT = "Not enough information is available"
CONFIDENCE = ("high", "medium", "low")
PUBLICATION_KEYS = ("title", "authors", "journal", "year", "doi", "pmid", "pmcid")

# Limits of DOME Registry v3, from registry-ws/src/schema-document/limits.ts.
LIMITS = {"answer": 20_000, "quote": 2000, "title": 1000, "authors": 20_000, "tags": 50, "tag": 100}

PAGE_MARK = re.compile(r"^--- Page (\d+) ---[ \t]*$", re.MULTILINE)


def log(message: str) -> None:
    print(message, file=sys.stderr)


def emit(result: object) -> None:
    """Prints the one JSON result on stdout."""
    print(json.dumps(result, indent=2, ensure_ascii=False))


def load_json(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object.")
    return data


def is_answers_file(data: dict) -> bool:
    """True for the skill's working file, which keeps evidence beside each answer."""
    return isinstance(data.get("answers"), dict)


def is_null(value: object) -> bool:
    return isinstance(value, str) and value.strip().rstrip(".") == NULL_TEXT


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def read_pages(path: str | Path) -> tuple[list[str], bool]:
    """The pages of a saved text, and whether it had page marks.

    `extract_pdf_text.py` writes `--- Page N ---` before each page. Text from XML has no pages,
    so it counts as one page.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if Path(path).suffix.lower() == ".json":
        # Output of inspect_external_link.py: search its text values, not the JSON escapes.
        try:
            text = "\n\n".join(_strings(json.loads(text)))
        except ValueError:
            pass
    marks = list(PAGE_MARK.finditer(text))
    if not marks:
        return [text], False
    pages = []
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        pages.append(text[mark.end() : end].strip("\n"))
    return pages, True
