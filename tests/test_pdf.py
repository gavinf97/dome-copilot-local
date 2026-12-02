import asyncio
import os
from pathlib import Path

import pytest

from dome_copilot.core import pdf
from dome_copilot.core.errors import RunError

from .make_pdf import CANARY_SENTENCE, PAPER, make_pdf, paper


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
    assert page.startswith("[[536870912, 45, 0, 0], false")
