"""Runs the PDF reader in a process of its own, with limits, and checks what comes back.

The reader is a new process started with subprocess, not multiprocessing: nothing is pickled,
nothing of the app is imported again, and the parent can kill it whatever it is doing. From a
source or wheel install it is `python -I -B pdfworker.py`. In a frozen app, such as a PyInstaller
build, `sys.executable` is the app itself, so the app is started again with `--pdf-worker` and
its entry point hands the rest to `pdfworker.main` before anything else runs.
"""

import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import RunError
from .textutil import clean

WORKER = Path(__file__).with_name("pdfworker.py")
# The first argument that makes a frozen app run as the PDF reader. Not shown in any help.
WORKER_FLAG = "--pdf-worker"
# The root of the drive, so the reader finds no module in the folder it starts in.
START_FOLDER = os.path.abspath(os.sep)
# Windows needs these to start Python at all. Nothing else of the person's settings is passed on.
WINDOWS_KEEP = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")
# A one-file PyInstaller app sets these, so that a copy it starts uses the files it has unpacked.
FROZEN_KEEP = ("_PYI_", "_MEIPASS")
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


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def worker_command(*args: str, frozen: bool | None = None) -> list[str]:
    """The command that starts the reader with these arguments."""
    if is_frozen() if frozen is None else frozen:
        return [sys.executable, WORKER_FLAG, *args]
    return [sys.executable, "-I", "-B", str(WORKER), *args]


def worker_environment(
    environ: Mapping[str, str] | None = None,
    *,
    windows: bool | None = None,
    frozen: bool | None = None,
) -> dict[str, str]:
    """A bare environment, so the reader gets no key, proxy address or Python settings."""
    environ = os.environ if environ is None else environ
    windows = os.name == "nt" if windows is None else windows
    frozen = is_frozen() if frozen is None else frozen
    if windows:
        found = {name: environ[name] for name in WINDOWS_KEEP if name in environ}
    else:
        found = {"PATH": "/usr/bin:/bin"}
    if frozen:
        found |= {k: v for k, v in environ.items() if k.startswith(FROZEN_KEEP)}
    return found


def _start_options() -> dict[str, Any]:
    if os.name == "nt":
        # Its own process group and no console window. Windows has no sessions to start.
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        return {"creationflags": flags}
    return {"start_new_session": True}


def _kill(process: asyncio.subprocess.Process) -> None:
    # Once the reader has ended and been reaped, its process id may belong to another program.
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if os.name == "nt":
            process.kill()
        else:
            # The whole group, in case the reader started anything.
            os.killpg(process.pid, signal.SIGKILL)


async def _read(path: Path, *more: str) -> Paper:
    process = await asyncio.create_subprocess_exec(
        *worker_command(str(path), str(MAX_PAGES), str(MAX_CHARACTERS), *more),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=worker_environment(),
        cwd=START_FOLDER,
        **_start_options(),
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
        _kill(process)
        await asyncio.shield(process.wait())
    if process.returncode != 0:
        # The CPU limit ends the reader with SIGXCPU, which Windows does not have.
        cpu = getattr(signal, "SIGXCPU", None)
        raise fault("timeout" if cpu and process.returncode == -cpu else "malformed")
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
