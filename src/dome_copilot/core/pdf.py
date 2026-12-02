"""Runs the PDF reader in a process of its own, with limits, and checks what comes back."""

import asyncio
import contextlib
import json
import os
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .errors import RunError
from .textutil import clean

WORKER = Path(__file__).with_name("pdfworker.py")
MAX_PAGES = 300
MAX_CHARACTERS = 600_000
WALL_SECONDS = 60
MIN_CHARACTERS = 200

_MESSAGES = {
    "not_pdf": ("bad_pdf", "This file is not a PDF. Choose the PDF of the paper."),
    "encrypted": (
        "bad_pdf",
        "This PDF has a password, so save a copy without one and try again.",
    ),
    "malformed": ("bad_pdf", "This PDF could not be read and may be damaged."),
    "timeout": ("bad_pdf", "This PDF took too long to read, please try a simpler copy."),
    "too_long": (
        "too_long",
        f"The files are longer than {MAX_PAGES} pages or {MAX_CHARACTERS:,} characters each. "
        "Remove parts that are not needed.",
    ),
    "no_text": (
        "no_text",
        "This PDF has no readable text and may be a scan, please use a copy with selectable text.",
    ),
}


# These can also come from a picture that is too much to draw.
_MAY_BE_DRAWING = (_MESSAGES["malformed"][1], _MESSAGES["timeout"][1])


def fault(kind: str) -> RunError:
    code, message = _MESSAGES[kind]
    return RunError(code, message)


def has_magic(head: bytes) -> bool:
    return b"%PDF-" in head[:1024]


@dataclass(frozen=True)
class Paper:
    """The text that a reader can see, and what was left out."""

    pages: list[str]
    # (page, letters left out, the words)
    hidden: list[tuple[int, int, str]] = field(default_factory=list, repr=False)
    scans: int = 0
    unchecked: int = 0


async def read_paper(path: Path) -> Paper:
    """Raises RunError with a clear code. A file that cannot be drawn is read without drawing."""
    try:
        return await _read(path)
    except RunError as error:
        if error.code != "bad_pdf" or error.message not in _MAY_BE_DRAWING:
            raise
    return await _read(path, "plain")


async def read_pages(path: Path) -> list[str]:
    return (await read_paper(path)).pages


async def _read(path: Path, *more: str) -> Paper:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        str(WORKER),
        str(path),
        str(MAX_PAGES),
        str(MAX_CHARACTERS),
        *more,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin"},
        cwd="/",
        start_new_session=True,
    )
    # JSON escapes can make one character six bytes long.
    cap = MAX_CHARACTERS * 6 + 10_000
    output = bytearray()
    try:
        async with asyncio.timeout(WALL_SECONDS):
            assert process.stdout is not None  # noqa: S101
            while chunk := await process.stdout.read(65_536):
                output += chunk
                if len(output) > cap:
                    raise fault("too_long")
            await process.wait()
    except TimeoutError:
        raise fault("timeout") from None
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await asyncio.shield(process.wait())
    if process.returncode != 0:
        raise fault("timeout" if process.returncode == -signal.SIGXCPU else "malformed")
    try:
        result = json.loads(output)
    except ValueError:
        raise fault("malformed") from None
    kind = result.get("error")
    if kind is not None:
        raise fault(kind if kind in _MESSAGES else "malformed")
    pages = [clean(p) for p in result.get("pages", []) if isinstance(p, str)]
    if sum(len("".join(p.split())) for p in pages) < MIN_CHARACTERS:
        raise fault("no_text")
    return Paper(pages, _hidden(result), _count(result, "scans"), _count(result, "unchecked"))


def _count(result: dict, name: str) -> int:
    value = result.get(name)
    return value if isinstance(value, int) and value >= 0 else 0


def _hidden(result: dict) -> list[tuple[int, int, str]]:
    rows = result.get("hidden")
    return [
        (row[0], row[1], clean(row[2]))
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, list)
        and len(row) == 3
        and isinstance(row[0], int)
        and isinstance(row[1], int)
        and isinstance(row[2], str)
    ]
