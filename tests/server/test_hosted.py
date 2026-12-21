"""A copy on the web: each browser has its own session, and no session sees another."""

import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from dome_copilot import envnames
from dome_copilot.server import hosted
from dome_copilot.server.fakes import FakeServices
from dome_copilot.server.hosted import COOKIE, Hosted, HostedServices, check_public, public_origins
from dome_copilot.server.services import ModelChoice, ServiceError

from .conftest import pdf

ORIGIN = "https://copilot.example.org"
REGISTRY = "https://registry.example.org"
TOKEN_A = "drs_" + "a" * 43
KEY_A, KEY_B = "key-of-visitor-a", "key-of-visitor-b"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Recorder(FakeServices):
    """Remembers what reached the services."""

    hosted = True

    def __init__(self):
        super().__init__()
        self.models_asked = []
        self.registry_calls = []

    async def list_models(self, provider, base_url, key):
        self.models_asked.append(key)
        return await super().list_models(provider, base_url, key)

    async def registry_test(self, registry_url, token):
        self.registry_calls.append((registry_url, token))
        return await super().registry_test(registry_url, token)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def services():
    return Recorder()


@pytest.fixture
def app(services, clock):
    return Hosted(services, origins=(ORIGIN,), registry=REGISTRY, clock=clock)


def browser(app, address="198.51.100.7", start=True) -> TestClient:
    client = TestClient(
        app, base_url=ORIGIN, headers={"origin": ORIGIN, "x-forwarded-for": address}
    )
    if start:
        assert client.get("/api/info").status_code == 200
    return client


def test_two_browsers_never_share_a_key_a_token_or_settings(app, services):
    a, b = browser(app), browser(app, "198.51.100.8")
    saved = a.put(
        "/api/settings",
        json={"provider": "openai", "model": "m-a", "keys": {"openai": KEY_A},
              "registryToken": TOKEN_A},
    ).json()  # fmt: skip
    assert saved["keysSet"] == ["openai"]
    assert saved["registryTokenSet"]
    seen = b.get("/api/settings")
    assert seen.json()["keysSet"] == []
    assert not seen.json()["registryTokenSet"]
    assert seen.json()["model"] == ""
    assert "m-a" not in seen.text
    refused = b.post("/api/models", json={"provider": "openai"})
    assert refused.status_code == 400
    b.put("/api/settings", json={"keys": {"openai": KEY_B}})
    a.post("/api/models", json={"provider": "openai"})
    b.post("/api/models", json={"provider": "openai"})
    assert services.models_asked == [KEY_A, KEY_B]


def test_a_paper_that_one_browser_found_is_unknown_to_another(app):
    a, b = browser(app), browser(app)
    found = a.post("/api/resolve", json={"identifier": "PMC123456"}).json()["id"]
    form = {"provider": "openai", "model": "m", "key": KEY_B, "resolved": found}
    assert b.post("/api/runs", data=form).status_code == 410
    assert b.post("/api/paper-pdf", json={"id": found}).status_code == 410


def test_one_browser_cannot_cancel_the_run_of_another(app):
    a, b = browser(app), browser(app)
    form = {"provider": "openai", "model": "m", "key": KEY_A}
    with a.stream("POST", "/api/runs", data=form, files={"pdf": ("p.pdf", pdf())}) as run:
        assert run.status_code == 200
        run_id = run.headers["x-run-id"]
        assert b.post("/api/runs/cancel", json={"runId": run_id}).json() == {"cancelled": False}
        assert b.post("/api/runs/cancel", json={}).json() == {"cancelled": False}


def test_the_cookie_is_locked_down_and_random(app):
    cookies = [browser(app, start=False).get("/api/info").headers["set-cookie"] for _ in range(2)]
    assert cookies[0] != cookies[1]
    for part in ("Path=/", "Secure", "HttpOnly", "SameSite=Strict"):
        assert part in cookies[0]
    assert cookies[0].startswith("__Host-")
    assert "Domain" not in cookies[0]


@pytest.mark.parametrize("value", ["", "x", "A" * 43, "../" + "a" * 40])
def test_a_made_up_cookie_opens_nothing(app, value):
    client = browser(app, start=False)
    response = client.get("/api/settings", headers={"cookie": f"{COOKIE}={value}"})
    assert response.status_code == 401
    assert "reload" in response.json()["detail"]


def test_an_ended_session_is_not_replaced_in_silence(app, clock):
    client = browser(app)
    client.put("/api/settings", json={"keys": {"openai": KEY_A}})
    store = next(iter(app.sessions.values())).settings
    clock.now += hosted.IDLE_SECONDS + 1
    assert client.get("/api/settings").status_code == 401
    assert not app.sessions
    assert not store.key_for("openai")


def test_a_session_ends_after_its_whole_life_though_it_is_used(app, clock):
    client = browser(app)
    for _ in range(12):
        clock.now += 3600
        assert client.get("/api/settings").status_code == 200
    clock.now += 1
    assert client.get("/api/settings").status_code == 401


def test_forget_deletes_the_keys_at_once(app):
    client = browser(app)
    client.put("/api/settings", json={"keys": {"openai": KEY_A}, "registryToken": TOKEN_A})
    store = next(iter(app.sessions.values())).settings
    gone = client.post("/api/forget", json={})
    assert gone.status_code == 200
    assert "Max-Age=0" in gone.headers["set-cookie"]
    assert not app.sessions
    assert not store.registry_token()
    assert not store.key_for("openai")


def test_the_token_goes_to_the_registry_of_the_server_only(app, services):
    client = browser(app)
    settings = client.put(
        "/api/settings", json={"registryUrl": "https://evil.example", "registryToken": TOKEN_A}
    ).json()
    assert settings["registryUrl"] == REGISTRY
    client.post("/api/registry/test", json={"registryUrl": "https://evil.example"})
    assert services.registry_calls == [(REGISTRY, TOKEN_A)]


def test_a_key_of_the_owner_in_the_environment_is_never_used(app, monkeypatch, tmp_path):
    monkeypatch.setenv(envnames.key_env_name("openai"), "owner-key")
    monkeypatch.setenv(envnames.REGISTRY_TOKEN, TOKEN_A)
    (tmp_path / ".env").write_text("DOME_COPILOT_KEY_OPENAI=owner-key\n")
    monkeypatch.chdir(tmp_path)
    client = browser(app)
    seen = client.get("/api/settings").json()
    assert seen["keysSet"] == []
    assert not seen["registryTokenSet"]
    assert client.post("/api/models", json={"provider": "openai"}).status_code == 400


def test_nothing_is_written_to_disk_or_the_log(app, tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(envnames.HOME, str(tmp_path / "home"))
    caplog.set_level(logging.DEBUG)
    client = browser(app)
    answer = client.put(
        "/api/settings",
        json={"provider": "openai", "keys": {"openai": KEY_A}, "registryToken": TOKEN_A},
    )
    assert KEY_A not in answer.text
    assert TOKEN_A not in answer.text
    assert KEY_A not in caplog.text
    assert TOKEN_A not in caplog.text
    assert not (tmp_path / "home").exists()


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1:8765", "copilot.example.org:8765"])
def test_another_host_is_refused(app, host):
    assert browser(app, start=False).get("/api/info", headers={"host": host}).status_code == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://copilot.example.org"])
def test_another_origin_is_refused(app, origin):
    client = browser(app)
    assert client.get("/api/settings", headers={"origin": origin}).status_code == 403


def test_a_change_needs_an_origin_and_the_same_site(app):
    client = browser(app)
    del client.headers["origin"]
    assert client.put("/api/settings", json={}).status_code == 403
    cross = {"origin": ORIGIN, "sec-fetch-site": "same-site"}
    assert client.put("/api/settings", json={}, headers=cross).status_code == 403


def test_the_health_check_needs_no_host(app):
    client = browser(app, start=False)
    assert client.get("/health", headers={"host": "127.0.0.1:8765"}).json() == {"status": "ok"}


def test_the_page_says_that_it_is_hosted_and_keeps_its_headers(app):
    page = browser(app, start=False).get("/use")
    assert "<html data-site data-hosted " in page.text
    assert 'aria-label="Main"' in page.text
    assert 'id="forget"' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-cache"
    assert not app.sessions


def test_too_many_sessions_from_one_address_are_refused_and_others_go_on(app, monkeypatch):
    monkeypatch.setitem(hosted.RATES, "session", (2, 3600))
    browser(app), browser(app)
    assert browser(app, start=False).get("/api/info").status_code == 429
    browser(app, "203.0.113.9")


def test_the_last_forwarded_address_counts_and_ipv6_counts_by_network(app, monkeypatch):
    monkeypatch.setitem(hosted.RATES, "session", (1, 3600))
    browser(app, "1.1.1.1, 198.51.100.7")
    second = browser(app, "2.2.2.2, 198.51.100.7", start=False)
    assert second.get("/api/info").status_code == 429
    browser(app, "2001:db8:1:2::1")
    assert browser(app, "2001:db8:1:2::99", start=False).get("/api/info").status_code == 429


def test_a_full_server_drops_an_empty_session_but_never_one_with_a_key(app, monkeypatch):
    monkeypatch.setattr(hosted, "MAX_SESSIONS", 2)
    keeper = browser(app)
    keeper.put("/api/settings", json={"keys": {"openai": KEY_A}})
    other = browser(app)
    third = browser(app)
    assert keeper.get("/api/settings").status_code == 200
    assert other.get("/api/settings").status_code == 401
    third.put("/api/settings", json={"keys": {"openai": KEY_B}})
    assert browser(app, start=False).get("/api/info").status_code == 503


def test_runs_have_a_limit_in_all_and_for_each_address(app, monkeypatch):
    form = {"provider": "openai", "model": "m", "key": KEY_A}
    client = browser(app)
    app.runs.held = {"203.0.113.1": hosted.MAX_RUNS}
    assert client.post("/api/runs", data=form, files={"pdf": ("p.pdf", pdf())}).status_code == 503
    app.runs.held = {}
    monkeypatch.setitem(hosted.RATES, "run", (1, 3600))
    assert client.post("/api/runs", data=form, files={"pdf": ("p.pdf", pdf())}).status_code == 200
    assert app.runs.held == {}
    assert client.post("/api/runs", data=form, files={"pdf": ("p.pdf", pdf())}).status_code == 429


@pytest.mark.parametrize(
    "typed",
    [
        "http://localhost:11434",
        "https://localhost/v1",
        "https://mongo/v1",
        "https://registry-ws",
        "https://10.0.0.5/v1",
        "https://192.168.238.2/v1",
        "https://169.254.169.254/latest",
        "https://8.8.8.8/v1",
        "https://2130706433/v1",
        "https://[2606:4700::1111]/v1",
        "https://api.example.org:27017/v1",
        "http://api.example.org/v1",
        "https://host.docker.internal/v1",
    ],
)
def test_only_public_https_names_may_be_called(typed):
    with pytest.raises(ServiceError):
        check_public(typed)


def test_known_providers_may_be_called_and_local_ones_are_not_listed():
    listed = HostedServices().list_providers()
    assert listed
    assert not any(p["local"] or "key_env" in p for p in listed)
    for p in listed:
        if p["base_url"] and "{" not in p["base_url"]:
            check_public(p["base_url"])


async def _probe(url):
    return await HostedServices().probe(ModelChoice("custom", "m", url, KEY_A))


def test_the_services_check_the_address_themselves():
    with pytest.raises(ServiceError):
        asyncio.run(_probe("https://mongo/v1"))


def test_origins_must_be_https():
    assert public_origins(f"{ORIGIN}/, https://b.example.org") == (ORIGIN, "https://b.example.org")
    for bad in ("", "http://a.example.org", "https://a.example.org/x", "a.example.org"):
        with pytest.raises(ValueError, match=envnames.PUBLIC_ORIGINS):
            public_origins(bad)


def test_made_up_provider_names_are_refused(app):
    client = browser(app)
    assert client.put("/api/settings", json={"keys": {"made-up": "x"}}).status_code == 400


def test_a_crowded_address_gives_up_a_session_when_the_server_is_full(app, monkeypatch):
    monkeypatch.setattr(hosted, "MAX_SESSIONS", 4)
    monkeypatch.setattr(hosted, "FAIR_SESSIONS", 1)
    keeper = browser(app, "203.0.113.9")
    greedy = [browser(app) for _ in range(3)]
    for client in (keeper, *greedy):
        client.put("/api/settings", json={"keys": {"openai": KEY_A}})
    browser(app, "203.0.113.10")
    assert keeper.get("/api/settings").status_code == 200
    assert greedy[0].get("/api/settings").status_code == 401


def test_reports_are_counted_and_limited_in_size(app, monkeypatch):
    client = browser(app)
    long = {"answers": [{"value": "a\n" * 5000}]}
    assert client.post("/api/export", json=long).status_code == 413
    assert client.post("/api/export", json={"x": "a" * 600_000}).status_code == 413
    assert client.put("/api/settings", json={"x": "a" * 70_000}).status_code == 413
    monkeypatch.setitem(hosted.RATES, "export", (2, 3600))
    assert client.post("/api/export", json={}).status_code == 429


def _drive(app, scope_more, receive, sent):
    async def send(message):
        sent.append(message)

    scope = {"type": "http", "http_version": "1.1", "query_string": b"", "client": ("1.2.3.4", 1),
             "scheme": "https", "root_path": "", "server": ("x", 443), **scope_more}  # fmt: skip
    return app(scope, receive, send)


def test_a_stalled_upload_holds_no_run_place_and_ends(app, monkeypatch):
    monkeypatch.setattr(hosted, "UPLOAD_SECONDS", 0.2)
    monkeypatch.setattr(hosted, "BODY_SECONDS", 0.2)
    client = browser(app)
    cookie = f"{COOKIE}={next(iter(app.sessions))}"
    headers = [(b"host", b"copilot.example.org"), (b"origin", ORIGIN.encode()),
               (b"cookie", cookie.encode()), (b"content-length", b"1000"),
               (b"content-type", b"multipart/form-data; boundary=x")]  # fmt: skip

    async def stalled():
        await asyncio.sleep(60)

    async def both():
        for path, method in (("/api/runs", "POST"), ("/api/settings", "PUT")):
            sent = []
            going = asyncio.create_task(
                _drive(app, {"path": path, "method": method, "headers": headers}, stalled, sent)
            )
            await asyncio.sleep(0.05)
            assert app.runs.held == {}
            await asyncio.wait_for(going, 2)
            assert sent[0]["status"] == 408
        app._sweeper.cancel()

    asyncio.run(both())
    assert app.uploads.held == {}
    assert app.calls.held == {}
    assert next(iter(app.sessions.values())).active == 0
    assert client.get("/api/settings").status_code == 200
