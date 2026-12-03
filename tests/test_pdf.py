import asyncio
import json
import os
import shlex
import sys
from pathlib import Path

import pytest

from dome_copilot import cli
from dome_copilot.core import pdf, pdfworker
from dome_copilot.core.errors import RunError

from .make_pdf import CANARY_SENTENCE, PAPER, make_pdf, paper

# os.kill(pid, 0) ends a process on Windows, and Windows has no resource limits.
posix_only = pytest.mark.skipif(os.name == "nt", reason="needs POSIX signals and limits")


def read(tmp_path: Path, data: bytes) -> list[str]:
    path = tmp_path / "x.pdf"
    path.write_bytes(data)
    return asyncio.run(pdf.read_pages(path))


def refused(tmp_path: Path, data: bytes) -> RunError:
    with pytest.raises(RunError) as caught:
        read(tmp_path, data)
    assert CANARY_SENTENCE not in caught.value.message
    return caught.value


def test_reads_each_page(tmp_path):
    pages = read(tmp_path, paper())
    assert len(pages) == len(PAPER)
    assert CANARY_SENTENCE in pages[0]
    assert "five-fold cross-validation" in pages[1]


@pytest.mark.parametrize("data", [b"", b"hello", b"<html>", b"\x00" * 5000, b"PK\x03\x04" * 100])
def test_other_files_are_refused(tmp_path, data):
    assert refused(tmp_path, data).code == "bad_pdf"


@pytest.mark.parametrize("data", [b"%PDF-1.4\n", b"%PDF-1.7\n" + b"\xff" * 4000, paper()[:300]])
def test_damaged_files_are_refused(tmp_path, data):
    assert refused(tmp_path, data).code in ("bad_pdf", "no_text")


def test_password_is_named(tmp_path):
    error = refused(tmp_path, make_pdf(PAPER, encrypted=True))
    assert error.code == "bad_pdf"
    assert "password" in error.message


def test_a_scan_has_no_text(tmp_path):
    assert refused(tmp_path, make_pdf([[], []])).code == "no_text"


def test_too_many_pages(tmp_path):
    assert refused(tmp_path, make_pdf([["x"]] * (pdf.MAX_PAGES + 1))).code == "too_long"


def test_too_many_characters(tmp_path):
    line = b"(" + b"x" * 900 + b") Tj T* "
    stream = b"BT /F1 1 Tf 1 TL 5 800 Td " + line * 700 + b" ET"
    assert refused(tmp_path, make_pdf([[]], streams=[stream])).code == "too_long"


def test_a_decompression_bomb_is_stopped(tmp_path):
    bomb = make_pdf([[]], streams=[b" " * 800_000_000])
    assert len(bomb) < 2_000_000
    assert refused(tmp_path, bomb).code in ("bad_pdf", "no_text", "too_long")


@posix_only
def test_a_slow_file_is_killed(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    worker = tmp_path / "slow.py"
    worker.write_text(
        f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)"
    )
    monkeypatch.setattr(pdf, "WORKER", worker)
    monkeypatch.setattr(pdf, "WALL_SECONDS", 1)
    assert refused(tmp_path, paper()).code == "bad_pdf"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


@posix_only
def test_a_cancel_kills_the_reader(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    worker = tmp_path / "slow.py"
    worker.write_text(
        f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)"
    )
    monkeypatch.setattr(pdf, "WORKER", worker)

    async def go():
        task = asyncio.create_task(pdf.read_pages(tmp_path / "x.pdf"))
        while not pid_file.exists() or not pid_file.read_text():  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


class _Ended:
    """A reader that has ended and been reaped, so its process id may now be another program's."""

    pid = 424242
    returncode = 0

    def kill(self):
        raise AssertionError("an ended reader must not be signalled")


class _Running(_Ended):
    returncode = None

    def __init__(self):
        self.killed = False

    def kill(self):
        self.killed = True


@pytest.mark.parametrize("code", [0, 1, -9])
def test_an_ended_reader_is_not_signalled(monkeypatch, code):
    sent = []
    # Windows has no killpg, so the stand-in is added there.
    monkeypatch.setattr(pdf.os, "killpg", lambda pid, sig: sent.append((pid, sig)), raising=False)
    ended = _Ended()
    ended.returncode = code
    pdf._kill(ended)
    assert sent == []


@posix_only
def test_a_running_reader_is_killed_with_its_group(monkeypatch):
    sent = []
    monkeypatch.setattr(pdf.os, "killpg", lambda pid, sig: sent.append((pid, sig)))
    pdf._kill(_Running())
    assert sent == [(_Running.pid, pdf.signal.SIGKILL)]


def test_a_worker_that_talks_too_much_is_stopped(tmp_path, monkeypatch):
    worker = tmp_path / "loud.py"
    worker.write_text("import sys\nwhile True: sys.stdout.write('x' * 100000)")
    monkeypatch.setattr(pdf, "WORKER", worker)
    assert refused(tmp_path, paper()).code == "too_long"


@pytest.mark.parametrize("output", ["", "nope", '{"error": "strange"}', '{"pages": [1, null]}'])
def test_odd_worker_output_is_refused(tmp_path, monkeypatch, output):
    worker = tmp_path / "odd.py"
    worker.write_text(f"print({output!r})")
    monkeypatch.setattr(pdf, "WORKER", worker)
    assert refused(tmp_path, paper()).code in ("bad_pdf", "no_text")


@posix_only
def test_the_worker_has_limits_and_no_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://egress:3128")
    worker = tmp_path / "look.py"
    real = str(pdf.WORKER)
    worker.write_text(
        "import sys, os, json, resource, importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('w', {real!r})\n"
        "w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)\n"
        "w.limit()\n"
        "r = [resource.getrlimit(k)[1] for k in (resource.RLIMIT_AS, resource.RLIMIT_CPU,"
        " resource.RLIMIT_FSIZE, resource.RLIMIT_CORE)]\n"
        "text = json.dumps([r, 'HTTPS_PROXY' in os.environ, sorted(os.environ)]) + 'x' * 300\n"
        "print(json.dumps({'pages': [text]}))\n"
    )
    monkeypatch.setattr(pdf, "WORKER", worker)
    page = read(tmp_path, paper())[0]
    limits, proxy = json.loads(page.rstrip("x"))[:2]
    assert limits[1:] == [45, 0, 0]
    assert proxy is False
    # macOS refuses a limit on the address space, and the worker leaves it out there.
    if sys.platform.startswith("linux"):
        assert limits[0] == 536870912


def test_the_reader_is_this_python_from_a_source_install():
    command = pdf.worker_command("x.pdf", "300", "600000", frozen=False)
    assert command == [sys.executable, "-I", "-B", str(pdf.WORKER), "x.pdf", "300", "600000"]


def test_a_frozen_app_starts_itself_as_the_reader():
    command = pdf.worker_command("x.pdf", "300", "600000", "plain", frozen=True)
    assert command == [sys.executable, "--pdf-worker", "x.pdf", "300", "600000", "plain"]
    assert pdf.WORKER_FLAG == cli.PDF_WORKER


def test_the_reader_gets_a_bare_environment():
    person = {
        "PATH": "/home/me/bin",
        "HTTPS_PROXY": "http://egress:3128",
        "DOME_COPILOT_KEY": "sk-canary",
        "PYTHONPATH": "/home/me/evil",
        "SYSTEMROOT": r"C:\Windows",
        "TEMP": r"C:\Temp",
        "_PYI_APPLICATION_HOME_DIR": "/home/me/_MEI1",
        "_MEIPASS2": "/home/me/_MEI1",
    }
    assert pdf.worker_environment(person, windows=False, frozen=False) == {"PATH": "/usr/bin:/bin"}
    assert pdf.worker_environment(person, windows=True, frozen=False) == {
        "SYSTEMROOT": r"C:\Windows",
        "TEMP": r"C:\Temp",
    }
    frozen = pdf.worker_environment(person, windows=True, frozen=True)
    assert frozen["_PYI_APPLICATION_HOME_DIR"] == frozen["_MEIPASS2"] == "/home/me/_MEI1"
    assert not {"PATH", "HTTPS_PROXY", "DOME_COPILOT_KEY", "PYTHONPATH"} & set(frozen)


def test_the_command_reads_a_pdf_when_started_as_the_reader(tmp_path, monkeypatch, capsys):
    # The limits would hold for the rest of the tests in this process, so they are left out here.
    monkeypatch.setattr(pdfworker, "resource", None)
    path = tmp_path / "x.pdf"
    path.write_bytes(paper())
    assert cli.main(["--pdf-worker", str(path), "300", "600000", "plain"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert CANARY_SENTENCE in result["pages"][0]


@pytest.mark.parametrize("args", [[], ["x.pdf"], ["x.pdf", "many", "pages"]])
def test_the_reader_gives_an_error_for_bad_arguments(monkeypatch, capsys, args):
    monkeypatch.setattr(pdfworker, "resource", None)
    assert cli.main(["--pdf-worker", *args]) == 0
    assert json.loads(capsys.readouterr().out) == {"error": "malformed"}


def test_the_reader_flag_counts_only_first_and_is_not_in_the_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version", "--pdf-worker"])
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "pdf-worker" not in capsys.readouterr().out


@posix_only
def test_a_frozen_app_reads_a_paper_through_its_own_command(tmp_path, monkeypatch):
    # A stand-in for the frozen app: a program that runs `dome-copilot` with what it is given.
    seen = tmp_path / "seen"
    app = tmp_path / "dome-copilot"
    app.write_text(
        f'#!/bin/sh\necho "$1" > {shlex.quote(str(seen))}\n'
        f'exec {shlex.quote(sys.executable)} -I -B -m dome_copilot "$@"\n'
    )
    app.chmod(0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app))
    pages = read(tmp_path, paper())
    assert len(pages) == len(PAPER)
    assert CANARY_SENTENCE in pages[0]
    assert seen.read_text().strip() == "--pdf-worker"
