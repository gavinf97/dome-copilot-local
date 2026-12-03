"""The weekly address check. Only this computer is called."""

import importlib.util
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "check_providers.py"
spec = importlib.util.spec_from_file_location("check_providers", SCRIPT)
check_providers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_providers)

CATALOGUE = """
providers:
  - id: openai
    label: OpenAI
    base_url: https://api.openai.com/v1
  - id: ollama
    label: Ollama
    base_url: http://localhost:11434
    local: true
  - id: custom
    label: Custom address
    base_url: ""
  - id: azure
    label: Azure OpenAI
    base_url: https://{resource}.openai.azure.com/openai/v1
"""


@pytest.fixture
def answering():
    """A server that says 404 to everything, as an API root often does."""

    class Handler(BaseHTTPRequestHandler):
        seen: ClassVar[list[dict]] = []

        def log_message(self, *_):
            pass

        def do_GET(self):
            Handler.seen.append(dict(self.headers))
            self.send_response(404)
            self.send_header("content-length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", Handler.seen
    server.shutdown()
    server.server_close()


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_checks_only_fixed_addresses_away_from_this_computer():
    found = check_providers.providers(CATALOGUE)
    assert found == [check_providers.Provider("openai", "OpenAI", "https://api.openai.com/v1")]


def test_reads_a_plain_list_and_a_mapping():
    as_list = "- {id: a, base_url: 'https://a.example.org'}\n"
    as_map = "b: {label: B, base_url: 'https://b.example.org'}\n"
    assert [p.id for p in check_providers.providers(as_list)] == ["a"]
    assert [p.label for p in check_providers.providers(as_map)] == ["B"]
    with pytest.raises(ValueError, match="not a list"):
        check_providers.providers("just words")


def test_any_reply_counts_as_alive_and_no_key_is_sent(answering):
    address, seen = answering
    assert check_providers.probe(address) == (True, "HTTP 404")
    assert "Authorization" not in seen[0]
    assert seen[0]["User-Agent"] == check_providers.USER_AGENT


def test_a_closed_port_is_a_problem():
    alive, detail = check_providers.probe(f"http://127.0.0.1:{closed_port()}/v1", timeout=5)
    assert alive is False
    assert detail.startswith("no connection")


def test_tries_again_before_it_counts():
    answers = iter([(False, "no connection (gaierror)"), (True, "HTTP 401")])
    provider = check_providers.Provider("a", "A", "https://a.example.org")
    result = check_providers.check([provider], lambda _: next(answers), pause=0)
    assert result == [check_providers.Result(provider, True, "HTTP 401")]


def test_writes_a_report_only_when_something_failed(tmp_path, monkeypatch):
    catalogue = tmp_path / "providers.yml"
    catalogue.write_text(CATALOGUE)
    report = tmp_path / "report.md"
    monkeypatch.setattr(check_providers, "probe", lambda _: (True, "HTTP 401"))
    arguments = ["--catalogue", str(catalogue), "--report", str(report), "--date", "2026-12-02"]
    assert check_providers.main(arguments) == 0
    assert not report.exists()

    monkeypatch.setattr(check_providers, "probe", lambda _: (False, "no connection (gaierror)"))
    monkeypatch.setattr(check_providers, "PAUSE", 0)
    assert check_providers.main(arguments) == 1
    text = report.read_text()
    assert "2026-12-02 found 1 of 1" in text
    assert "| OpenAI | https://api.openai.com/v1 | no connection (gaierror) |" in text
    assert "\u2014" not in text
    assert "\u2013" not in text


def test_an_unreadable_catalogue_stops_with_2(tmp_path):
    report = tmp_path / "report.md"
    assert (
        check_providers.main(["--catalogue", str(tmp_path / "no.yml"), "--report", str(report)])
        == 2
    )
    assert "could not be read" in report.read_text()
