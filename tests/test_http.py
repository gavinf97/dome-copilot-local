"""The size cap and the deadline of the one GET for public services. No network."""

import functools

import httpx
import pytest

from dome_copilot.sources import http

CHUNK = 65_536


@pytest.fixture
def serve(monkeypatch):
    """Answers every GET with the bytes that `parts` yields, in chunks, through a stand-in."""

    def use(parts):
        def answer(request):
            return httpx.Response(200, content=parts())

        transport = httpx.MockTransport(answer)
        client = functools.partial(httpx.Client, transport=transport)
        monkeypatch.setattr(http.httpx, "Client", client)

    return use


def test_the_default_cap_is_about_25_mb():
    assert http.MAX_BYTES == 25 * 1024 * 1024


def test_a_small_answer_is_read_whole(serve):
    serve(lambda: iter([b"abc", b"def"]))
    got = http.get("https://example.org/x")
    assert got.status == 200
    assert got.content == b"abcdef"


def test_an_answer_over_the_cap_is_cut_off(serve):
    serve(lambda: (b"x" * CHUNK for _ in range(5)))
    with pytest.raises(http.TooLarge):
        http.get("https://example.org/x", limit=4 * CHUNK)


def test_get_uses_the_cap_and_a_deadline_by_default():
    defaults = http.get.__kwdefaults__
    assert defaults["limit"] == 25 * 1024 * 1024
    assert 0 < defaults["deadline"] <= 300


def test_a_slow_answer_is_cut_off_at_the_deadline(serve, monkeypatch):
    """Each read comes in time, but the download as a whole goes on too long."""
    now = [1000.0]
    monkeypatch.setattr(http, "_clock", lambda: now[0])

    def trickle():
        for _ in range(100):
            now[0] += 5.0
            yield b"x"

    serve(trickle)
    with pytest.raises(http.TooSlow):
        http.get("https://example.org/x", deadline=30.0)
    assert now[0] < 1000.0 + 100 * 5.0


def test_an_answer_within_the_deadline_is_read(serve, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(http, "_clock", lambda: now[0])

    def steady():
        for _ in range(5):
            now[0] += 1.0
            yield b"y"

    serve(steady)
    assert http.get("https://example.org/x", deadline=30.0).content == b"yyyyy"


def test_too_slow_is_one_of_the_faults_callers_catch():
    assert http.TooSlow in http.FAULTS


HOSTS = frozenset({"files.example.org"})


@pytest.fixture
def route(monkeypatch):
    """Answers each GET through `answer(request)`, and keeps every address that was asked."""
    asked = []

    def use(answer):
        def record(request):
            asked.append(str(request.url))
            return answer(request)

        transport = httpx.MockTransport(record)
        monkeypatch.setattr(
            http.httpx, "Client", functools.partial(httpx.Client, transport=transport)
        )
        return asked

    return use


def moved(to):
    return lambda request: (
        httpx.Response(302, headers={"location": to})
        if request.url.path == "/start"
        else httpx.Response(200, content=b"%PDF-1.7 end")
    )


def test_a_redirect_on_an_allowed_host_is_followed(route):
    asked = route(moved("/end.pdf"))
    got = http.get("https://files.example.org/start", hosts=HOSTS)
    assert got.content == b"%PDF-1.7 end"
    assert asked == ["https://files.example.org/start", "https://files.example.org/end.pdf"]


@pytest.mark.parametrize(
    "to",
    [
        "https://elsewhere.example.org/end.pdf",
        "http://files.example.org/end.pdf",
        "https://files.example.org:8443/end.pdf",
        "file:///etc/passwd",
    ],
)
def test_a_redirect_away_from_the_allowed_hosts_is_refused(route, to):
    asked = route(moved(to))
    with pytest.raises(http.NotAllowed):
        http.get("https://files.example.org/start", hosts=HOSTS)
    assert asked == ["https://files.example.org/start"]


@pytest.mark.parametrize(
    "url", ["https://elsewhere.example.org/x.pdf", "http://files.example.org/x.pdf"]
)
def test_an_address_off_the_allowed_hosts_is_never_asked(route, url):
    asked = route(lambda request: httpx.Response(200, content=b"%PDF-1.7"))
    with pytest.raises(http.NotAllowed):
        http.get(url, hosts=HOSTS)
    assert asked == []


def test_redirects_in_a_circle_end(route):
    asked = route(lambda request: httpx.Response(302, headers={"location": "/start"}))
    with pytest.raises(http.NotAllowed):
        http.get("https://files.example.org/start", hosts=HOSTS)
    assert len(asked) == http.MAX_REDIRECTS + 1


def test_not_allowed_is_one_of_the_faults_callers_catch():
    assert issubclass(http.NotAllowed, http.FAULTS)
