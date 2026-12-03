#!/usr/bin/env python3
"""Checks that every quote in the answers file is in the saved text of the paper.

Each answer quotes the paper word for word. This script looks for each quote in the texts you
pass with --text: the main text, supplementary texts, and any saved external page. It ignores
differences in spaces, line breaks, ligatures, quote marks and hyphens at line ends, the same way
DOME Copilot does, but it does not accept changed or missing words.

Usage:
    python3 check_quotes.py dome-answers.json --text work/main.txt [--text work/supp1.txt] [--write]

--write adds the page where each quote was found to the answers file, for texts that have page
marks from extract_pdf_text.py. Prints one JSON object on stdout. Exit code 0 when every quote is
found, 1 when any is missing, 2 when the input cannot be read.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dome_common import PATHS, emit, is_null, load_json, read_pages  # noqa: E402

try:  # The package version, when dome-copilot-local is installed.
    from dome_copilot.core.textutil import MIN_QUOTE, QuoteFinder, clean, fold  # type: ignore
    TEXTUTIL = "dome_copilot.core.textutil"
except ImportError:  # The copy bundled with the skill.
    from dome_textutil import MIN_QUOTE, QuoteFinder, clean, fold  # noqa: E402
    TEXTUTIL = "bundled dome_textutil"


def _quotes_of(answer: dict) -> list[str]:
    quotes = []
    if isinstance(answer.get("quote"), str) and answer["quote"].strip():
        quotes.append(answer["quote"])
    for extra in answer.get("extra_quotes") or []:
        if isinstance(extra, str) and extra.strip():
            quotes.append(extra)
    return quotes


def _document_hint(answer: dict, names: list[str]) -> int:
    """The text to look in first: the one named by `document`, or by a supplementary source."""
    wanted = answer.get("document") or ""
    source = str(answer.get("source") or "")
    if not wanted and source.startswith("supplementary:"):
        wanted = source.split(":", 1)[1]
    if wanted:
        stem = Path(wanted).stem
        for i, name in enumerate(names):
            if name == wanted or Path(name).stem == stem or Path(name).stem.startswith(stem):
                return i
    return 0


def check(answers_file: dict, texts: list[str]) -> dict:
    documents, paged, names = [], [], []
    for path in texts:
        pages, has_pages = read_pages(path)
        documents.append([clean(page) for page in pages])
        paged.append(has_pages)
        names.append(Path(path).name)
    finder = QuoteFinder(documents)

    results, missing, found_count = [], 0, 0
    items: list[tuple[str, dict]] = [
        (path, answer) for path, answer in (answers_file.get("answers") or {}).items() if isinstance(answer, dict)
    ]
    for i, detail in enumerate(answers_file.get("details") or []):
        if isinstance(detail, dict):
            items.append((f"{detail.get('path')}#{detail.get('key')} (details[{i}])", detail))

    for path, answer in items:
        quotes = _quotes_of(answer)
        if not quotes:
            if is_null(answer.get("value")) or answer.get("value") in (None, "", []):
                results.append({"path": path, "status": "no_quote_needed"})
            else:
                missing += 1
                results.append({"path": path, "status": "no_quote",
                                "message": "This answer has no quote, so add the exact words from the paper."})
            continue
        hint = _document_hint(answer, names)
        page = answer.get("page") if isinstance(answer.get("page"), int) else None
        for n, quote in enumerate(quotes):
            label = "quote" if n == 0 else f"extra_quotes[{n - 1}]"
            if len(fold(quote)) < MIN_QUOTE:
                missing += 1
                results.append({"path": path, "which": label, "status": "too_short",
                                "message": f"The quote is shorter than {MIN_QUOTE} letters, so quote a whole phrase."})
                continue
            where = finder.find(quote, hint, page)
            if where is None:
                missing += 1
                results.append({"path": path, "which": label, "status": "not_found",
                                "message": "These words are not in the saved text, so copy the quote again from the text."})
                continue
            d, p = where
            found_count += 1
            entry = {"path": path, "which": label, "status": "found", "document": names[d]}
            if paged[d]:
                entry["page"] = p
            results.append(entry)
            if n == 0:
                if paged[d]:
                    answer["page"] = p
                answer["document"] = names[d]

    unknown = sorted(set((answers_file.get("answers") or {})) - set(PATHS))
    return {
        "ok": missing == 0 and not unknown,
        "found": found_count,
        "problems": missing,
        "unknown_paths": unknown,
        "textutil": TEXTUTIL,
        "texts": names,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that every quote in a DOME answers file is in the saved paper text.")
    parser.add_argument("answers", help="The answers file, such as dome-answers.json")
    parser.add_argument("--text", action="append", required=True,
                        help="A saved text to search: main text first, then supplementary or external texts")
    parser.add_argument("--write", action="store_true",
                        help="Write the page and document of each found quote back to the answers file")
    args = parser.parse_args(argv)

    try:
        data = load_json(args.answers)
        for path in args.text:
            if not Path(path).is_file():
                raise FileNotFoundError(f"No text file at {path}.")
    except Exception as exc:  # noqa: BLE001
        emit({"ok": False, "error": str(exc)})
        return 2

    report = check(data, args.text)
    if args.write:
        Path(args.answers).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report["written"] = args.answers
    emit(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
