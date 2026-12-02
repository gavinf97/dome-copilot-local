"""The `dome-copilot` command. Only `--version` for now; the other commands come later."""

import argparse
from collections.abc import Sequence

from . import __version__


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(
        prog="dome-copilot",
        description="Draft a DOME entry from a paper with the model of your choice.",
    )
    found.add_argument("--version", action="version", version=f"dome-copilot {__version__}")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser().parse_args(argv)
    parser().print_help()
    return 0
