"""Shared test setup. No test uses the network: the Registry is a stand-in on 127.0.0.1."""

import json
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
REFERENCES = SKILL / "references"
sys.path.insert(0, str(SCRIPTS))


@pytest.fixture()
def answers_path(tmp_path: Path) -> Path:
    """A copy of the example answers file that a test may change."""
    target = tmp_path / "dome-answers.json"
    shutil.copy(REFERENCES / "answers_example_v1.json", target)
    return target


@pytest.fixture()
def paper_text() -> Path:
    return FIXTURES / "example_paper.txt"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def output(capsys: pytest.CaptureFixture) -> dict:
    """The one JSON object a script printed."""
    return json.loads(capsys.readouterr().out)


class FakeRegistry:
    """A stand-in for DOME Registry v3 that records each request."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.routes: dict[tuple[str, str], tuple[int, object, dict]] = {}
        self.working = {
            "id": "abc123",
            "rev": 4,
            "state": "draft",
            "publication": {"title": "BindPredict", "tags": []},
            "content": {"dataset": {}, "optimization": {}, "model": {}, "evaluation": {}},
            "provenance": {},
        }
        self.set("POST", "/api/resolve", 200, {"publication": {"title": "BindPredict"}, "duplicates": []})
        self.set("POST", "/api/entries", 201, {"id": "abc123", "rev": 0})
        self.set("GET", "/api/entries/abc123/working", 200, lambda: self.working)
        self.set("PATCH", "/api/entries/abc123/working", 200, {"id": "abc123", "rev": 5})
        handler = self._handler()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def set(self, method: str, path: str, status: int, body: object, headers: dict | None = None) -> None:
        self.routes[(method, path)] = (status, body, headers or {})

    def calls(self) -> list[tuple[str, str]]:
        return [(r["method"], r["path"]) for r in self.requests]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _handler(self) -> type:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # quiet
                pass

            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                fake.requests.append({
                    "method": self.command,
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": json.loads(raw) if raw else None,
                })
                status, body, headers = fake.routes.get(
                    (self.command, self.path), (404, {"statusCode": 404, "message": "Not found"}, {}))
                if callable(body):
                    body = body()
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = _serve

        return Handler


@pytest.fixture()
def registry():
    fake = FakeRegistry()
    yield fake
    fake.close()
