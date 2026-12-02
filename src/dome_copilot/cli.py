"""The `dome-copilot` command. Only `--version` for now; the other commands come later."""

import argparse
import sys
from collections.abc import Sequence

from . import __version__

# A frozen app starts itself again with this first argument to read a PDF. See core/pdf.py.
PDF_WORKER = "--pdf-worker"


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(
        prog="dome-copilot",
        description="Draft a DOME entry from a paper with the model of your choice.",
    )
    found.add_argument("--version", action="version", version=f"dome-copilot {__version__}")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == [PDF_WORKER]:
        # Before anything else is imported, so the reader starts quickly and loads little.
        from .core import pdfworker

        return pdfworker.main(args[1:])
    parser().parse_args(args)
    parser().print_help()
    return 0
