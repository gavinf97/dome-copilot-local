"""Only the page that the command line opened can drive the server."""

import asyncio
import logging

import pytest

from dome_copilot.server.app import Guard
from dome_copilot.server.fakes import FakeServices

from .conftest import BASE, PORT, TOKEN, make_client


@pytest.mark.parametrize("path", ["/", "/use"])
def test_the_page_loads_without_the_token(client, path):
    response = client.get(path, headers={"x-dome-token": ""})
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] in ("no-store", "no-cache")


@pytest.mark.parametrize("given", [None, "", "wrong", TOKEN + "x", TOKEN.upper()])
def test_every_api_call_needs_the_start_up_token(client, given):
    headers = {"x-dome-token": given} if given is not None else {}
    with make_client() as bare:
        bare.headers.pop("x-dome-token")
        response = bare.get("/api/info", headers=headers)
    assert response.status_code == 401
    assert "command line" in response.json()["detail"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/providers"),
        ("get", "/api/settings"),
        ("put", "/api/settings"),
        ("post", "/api/models"),
        ("post", "/api/probe"),
        ("post", "/api/resolve"),
        ("post", "/api/paper-pdf"),
        ("post", "/api/runs"),
        ("post", "/api/runs/cancel"),
        ("post", "/api/export"),
        ("post", "/api/registry/test"),
        ("post", "/api/registry/save"),
    ],
)
def test_no_route_answers_without_the_token(method, path):
    with make_client() as bare:
        bare.headers.pop("x-dome-token")
        response = bare.request(method.upper(), path, json={})
    assert response.status_code == 401


def test_the_right_token_is_let_through(client):
    response = client.get("/api/info")
    assert response.status_code == 200
    assert response.json()["demo"] is True
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "host",
    ["evil.example", f"evil.example:{PORT}", "127.0.0.1", f"127.0.0.1:{PORT + 1}", "0.0.0.0:8123"],
)
def test_a_bad_host_is_refused(client, host):
    for path in ("/", "/api/info", "/static/app.js"):
        response = client.get(path, headers={"host": host})
        assert response.status_code == 403, (host, path)


def test_localhost_by_name_is_allowed(client):
    response = client.get(
        "/api/info", headers={"host": f"localhost:{PORT}", "origin": f"http://localhost:{PORT}"}
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        f"http://127.0.0.1:{PORT + 1}",
        f"https://127.0.0.1:{PORT}",
        f"http://evil.example:{PORT}",
    ],
)
def test_a_bad_origin_is_refused(client, origin):
    response = client.post("/api/resolve", json={"identifier": "PMC1"}, headers={"origin": origin})
    assert response.status_code == 403
    response = client.get("/api/settings", headers={"origin": origin})
    assert response.status_code == 403


def test_a_cross_site_fetch_is_refused_even_without_an_origin(client):
    client.headers.pop("origin")
    response = client.get("/api/info", headers={"sec-fetch-site": "cross-site"})
    assert response.status_code == 403
    response = client.get("/api/info", headers={"sec-fetch-site": "same-origin"})
    assert response.status_code == 200


def test_serve_listens_on_loopback_only_and_prints_the_token_address(monkeypatch, capsys, store):
    import uvicorn

    from dome_copilot.server import app as server_app
    from dome_copilot.server.fakes import FakeServices

    seen = {}

    def run(self, sockets=None):
        seen["address"] = sockets[0].getsockname()
        seen["app"] = self.config.app
        for sock in sockets:
            sock.close()

    monkeypatch.setattr(uvicorn.Server, "run", run)
    server_app.serve(open_browser=False, port=0, services=FakeServices(), settings=store)
    host, port = seen["address"]
    assert host == "127.0.0.1"
    assert port > 0
    printed = capsys.readouterr().out
    assert f"http://127.0.0.1:{port}/use#token=" in printed
    assert isinstance(seen["app"], server_app.Guard)
    assert seen["app"].hosts == {f"127.0.0.1:{port}", f"localhost:{port}"}
    assert BASE.startswith("http://127.0.0.1:")


def test_health_needs_no_token_but_still_the_host():
    with make_client() as bare:
        bare.headers.pop("x-dome-token")
        response = bare.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert bare.get("/health", headers={"host": "evil.example"}).status_code == 403
        assert bare.get("/api/health").status_code == 401


def run_serve(monkeypatch, store, **given):
    import uvicorn

    from dome_copilot.server import app as server_app
    from dome_copilot.server.fakes import FakeServices

    seen = {}

    def run(self, sockets=None):
        seen["address"] = sockets[0].getsockname()[:2]
        seen["app"] = self.config.app
        for sock in sockets:
            sock.close()

    monkeypatch.setattr(uvicorn.Server, "run", run)
    server_app.serve(open_browser=False, services=FakeServices(), settings=store, **given)
    return seen


def test_host_and_port_come_from_the_environment(monkeypatch, store, capsys):
    monkeypatch.setenv("DOME_COPILOT_HOST", "0.0.0.0")  # noqa: S104 - as in Docker
    monkeypatch.setenv("DOME_COPILOT_PORT", "0")
    seen = run_serve(monkeypatch, store)
    host, port = seen["address"]
    assert host == "0.0.0.0"  # noqa: S104
    # The browser on the host machine still reaches it as 127.0.0.1 or localhost.
    assert seen["app"].hosts == {f"127.0.0.1:{port}", f"localhost:{port}"}
    assert f"http://127.0.0.1:{port}/use#token=" in capsys.readouterr().out


def test_the_default_port_is_8765_or_a_free_one_when_busy(monkeypatch, store):
    import socket

    monkeypatch.delenv("DOME_COPILOT_HOST", raising=False)
    monkeypatch.delenv("DOME_COPILOT_PORT", raising=False)
    busy = socket.socket()
    try:
        busy.bind(("127.0.0.1", 8765))
    except OSError:
        busy.close()
        busy = None  # Something else holds 8765 already, which is the same test.
    try:
        seen = run_serve(monkeypatch, store)
        assert seen["address"][0] == "127.0.0.1"
        assert seen["address"][1] != 8765
    finally:
        if busy is not None:
            busy.close()
    if busy is not None:
        seen = run_serve(monkeypatch, store)
        assert seen["address"] == ("127.0.0.1", 8765)


def test_an_explicit_busy_port_is_an_error(monkeypatch, store):
    import socket

    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    taken = busy.getsockname()[1]
    try:
        with pytest.raises(OSError):  # noqa: PT011 - the words differ by system
            run_serve(monkeypatch, store, port=taken)
    finally:
        busy.close()


def test_a_bad_port_in_the_environment_is_refused(monkeypatch, store):
    monkeypatch.setenv("DOME_COPILOT_PORT", "eighty")
    with pytest.raises(ValueError, match="DOME_COPILOT_PORT"):
        run_serve(monkeypatch, store)


def test_a_failure_gives_a_500_and_logs_only_its_type(caplog):
    secret = "sk-secret-0123456789 and the text of the paper"

    class Broken(FakeServices):
        def list_providers(self):
            raise RuntimeError(secret)

    caplog.set_level(logging.DEBUG)
    with make_client(Broken()) as client:
        response = client.get("/api/providers")
    assert response.status_code == 500
    assert secret not in response.text
    assert secret not in caplog.text
    assert "Traceback" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
    assert "RuntimeError" in caplog.text


def test_a_failure_after_the_answer_started_is_not_raised_again(caplog):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise ValueError("paper text")

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    scope = {
        "type": "http",
        "path": "/health",
        "headers": [(b"host", f"127.0.0.1:{PORT}".encode())],
    }
    asyncio.run(Guard(app, port=PORT, token=TOKEN)(scope, receive, send))
    assert [m["type"] for m in sent] == ["http.response.start"]
    assert "paper text" not in caplog.text
