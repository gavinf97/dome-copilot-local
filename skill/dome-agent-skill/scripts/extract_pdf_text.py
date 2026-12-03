#!/usr/bin/env python3
"""Saves the text of a PDF, with a mark before each page.

Uses PyMuPDF, with no OCR and no model downloads. Each page starts with a line `--- Page N ---`,
so answers can name the page of their quote and check_quotes.py can find it.

Carried over from dome-agent-skill. It now writes the text to a file and prints only a JSON
summary, so stdout is always JSON.

Usage:
    python3 extract_pdf_text.py <path/to/file.pdf> [--out FILE]

Without --out the text goes beside the PDF, as <file>.txt. Prints one JSON object on stdout:
    {"pdf": "...", "text": "...", "pages": 12, "characters": 53210, "warning": null}
Exit code 0 on success, 1 when the PDF cannot be read.
"""

import argparse
import json
import sys
from pathlib import Path


def extract_text(pdf_path: str) -> tuple[str, int]:
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    try:
        pages = [f"--- Page {i + 1} ---\n{page.get_text('text')}" for i, page in enumerate(doc)]
    finally:
        doc.close()
    return "\n\n".join(pages), len(pages)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Save the page-marked text of a PDF and print a JSON summary.")
    parser.add_argument("pdf_path")
    parser.add_argument("--out", help="Where to write the text. Default: beside the PDF, as <file>.txt")
    args = parser.parse_args(argv)

    out = Path(args.out) if args.out else Path(args.pdf_path).with_suffix(".txt")
    try:
        text, pages = extract_text(args.pdf_path)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"pdf": args.pdf_path, "error": f"The PDF could not be read: {exc}"}, indent=2))
        return 1

    warning = None
    body = "".join(line for line in text.splitlines() if not line.startswith("--- Page "))
    if not body.strip():
        warning = "No text was found, so the PDF may be scanned images. Say so in the notes."
    out.write_text(text, encoding="utf-8")
    print(json.dumps({"pdf": args.pdf_path, "text": str(out), "pages": pages, "characters": len(text),
                      "warning": warning}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
