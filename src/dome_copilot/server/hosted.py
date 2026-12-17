"""Hosted mode: one server on the web, with a separate private session for each browser.

It is off unless DOME_COPILOT_PUBLIC_ORIGINS names the https address of the site. On a person's own
computer `app.py` runs alone, and nothing here is used.

Each browser gets its own copy of the local app: its own key store, settings, papers and runs. So
one visitor cannot reach what another one typed, because no object is shared between them that
holds it. A random cookie says which copy a request belongs to.

Keys and the Registry token are held in memory only. They go when the person presses "Forget my
keys", after two hours without use, after twelve hours in all, or when the server restarts. The
environment never supplies a key here, so nobody can spend a key of the server's owner.
"""

import asyncio
import contextlib
import io
import ipaddress
import logging
import os
import re
import secrets
import tempfile
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import envnames
from ..providers import Refused, address
from ..providers.keys import KeyStore
from . import site
from .app import MAX_FILE, MB, STATIC, Guard, _problem, build_app
from .services import ModelChoice, ProbeResult, RunRequest, ServiceError, Services
from .settings import REGISTRY_TOKEN, BadSettings, MemoryKeys, SettingsStore
from .wiring import RealServices

log = logging.getLogger("dome_copilot.server")

# The __Host- prefix makes browsers refuse the cookie without https or from another host.
COOKIE = "__Host-dome_copilot"
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{43}")
IDLE_SECONDS = 2 * 3600
LIFE_SECONDS = 12 * 3600
SWEEP_SECONDS = 60
MAX_SESSIONS = 300
# An address with more sessions than this gives one up when the server is full.
FAIR_SESSIONS = 20
MAX_RUNS = 4
MAX_RUNS_EACH_ADDRESS = 2
# A run that takes longer is stopped, so that a slow upload cannot hold a place for ever.
RUN_SECONDS = 45 * 60
MAX_TOTAL = 50 * MB
# How many each visitor address may make, and in how many seconds.
RATES = {
    "session": (60, 3600),
    "run": (10, 3600),
    "lookup": (60, 3600),
    "export": (30, 3600),
    "registry": (60, 3600),
    "call": (240, 60),
}
MAX_ADDRESSES = 20_000
# The calls that cost more than a read of memory, and the rate that each one counts under.
COSTLY = {
    "/api/resolve": "lookup",
    "/api/paper-pdf": "lookup",
    "/api/models": "lookup",
    "/api/probe": "lookup",
    "/api/export": "export",
    "/api/registry/test": "registry",
    "/api/registry/save": "registry",
}
# A body is read whole before anything else happens, so a stalled one holds no place of a run.
BODY_SECONDS = 30
UPLOAD_SECONDS = 5 * 60
CALL_SECONDS = 180
MAX_BODY = 64 * 1024
MAX_ANSWERS_BODY = 500 * 1024
# Each line of an answer is a line of the PDF report.
MAX_ANSWERS_LINES = 4_000
MAX_UPLOAD = MAX_TOTAL + MB
MAX_UPLOADS = 6
MAX_UPLOADS_EACH_ADDRESS = 2
MAX_CALLS_EACH_SESSION = 6
MAX_CALLS_EACH_ADDRESS = 24
KEPT_LOOKUPS = 3
BUSY = "Other papers are being drafted now, so please try again in a few minutes."
ENDED = "Your session has ended, so reload this page to start a new one."
LOCAL_ONLY = "A model on your own computer works only in the DOME Copilot that you install there."


def public_origins(text: str) -> tuple[str, ...]:
    """The https origins in DOME_COPILOT_PUBLIC_ORIGINS, separated by commas."""
    found = []
    for part in (p.strip().rstrip("/") for p in text.split(",")):
        if not part:
            continue
        url = urlsplit(part)
        if url.scheme != "https" or not url.hostname or part != f"https://{url.netloc}":
            raise ValueError(f"{envnames.PUBLIC_ORIGINS} must hold https addresses with no path.")
        found.append(part.lower())
    if not found:
        raise ValueError(f"{envnames.PUBLIC_ORIGINS} names no address.")
    return tuple(found)


class HostedSettings(SettingsStore):
    """Settings of one session, in memory. No file, no keyring and no key from the environment."""

    def __init__(self, registry: str) -> None:
        self._registry = registry
        super().__init__(Path(os.devnull), MemoryKeys())
        # The same key finder as on a person's computer, with no environment and no .env file.
        self._found = KeyStore(self.keys, environ={}, env_file=Path(os.devnull))

    def _load(self) -> None:
        """Nothing is read: a session starts empty."""

    def _save(self) -> None:
        """Nothing is written."""

    def registry_token(self) -> str:
        return self.keys.get(REGISTRY_TOKEN)

    def registry_url(self) -> str:
        return self._registry

    def registry_for(self, asked: str) -> str:
        """Always the Registry of this server, so a token is never sent anywhere else."""
        return self._registry

    def update(self, data: dict[str, Any]) -> dict[str, Any]:
        keys = data.get("keys")
        if isinstance(keys, dict) and not set(keys) <= set(self.provider_ids()):
            raise BadSettings("Unknown provider name.")
        return super().update({k: v for k, v in data.items() if k != "registryUrl"})

    def holds_secret(self) -> bool:
        return bool(self._with_key) or bool(self.registry_token())

    def forget(self) -> None:
        self.keys = MemoryKeys()
        self._found.saved = self.keys
        self._with_key.clear()


def check_public(base_url: str) -> None:
    """Only https on port 443 of a public name. The proxy of the server checks the address behind
    the name as well, because a name can point to a private address."""
    try:
        found = address.check(base_url)
    except Refused as refused:
        raise ServiceError(refused.message) from None
    if found.local:
        raise ServiceError(LOCAL_ONLY)
    numbers = ":" in found.host or not re.search(r"\.[a-z][a-z0-9-]*$", found.host)
    if found.scheme != "https" or found.port not in (None, 443) or numbers:
        raise ServiceError("Use an https address with a name and no port number.")


class HostedServices(RealServices):
    """The real services without anything that runs on the server's own network."""

    hosted = True

    def list_providers(self) -> list[dict[str, Any]]:
        kept = [p for p in super().list_providers() if not p["local"]]
        return [{k: v for k, v in p.items() if k != "key_env"} for p in kept]

    async def list_models(self, provider: str, base_url: str, key: str) -> list[str]:
        check_public(base_url)
        return await super().list_models(provider, base_url, key)

    async def probe(self, choice: ModelChoice) -> ProbeResult:
        check_public(choice.base_url)
        return await super().probe(choice)

    async def start_run(self, request: RunRequest, emit: Any) -> None:
        check_public(request.choice.base_url)
        await super().start_run(request, emit)


@dataclass
class Session:
    app: ASGIApp
    settings: HostedSettings
    who: str
    made: float
    used: float
    active: int = 0
    tasks: set[Any] = field(default_factory=set, repr=False)

    def over(self, now: float) -> bool:
        if now - self.made > LIFE_SECONDS + RUN_SECONDS:
            return True
        return self.active == 0 and (
            now - self.used > IDLE_SECONDS or now - self.made > LIFE_SECONDS
        )


class Rates:
    """How often each visitor address did each thing lately."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._seen: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def allow(self, what: str, who: str) -> bool:
        most, seconds = RATES[what]
        now = self._clock()
        times = self._seen.setdefault((what, who), deque())
        self._seen.move_to_end((what, who))
        while times and now - times[0] > seconds:
            times.popleft()
        while len(self._seen) > MAX_ADDRESSES:
            self._seen.popitem(last=False)
        if len(times) >= most:
            return False
        times.append(now)
        return True


def visitor(scope: Scope, headers: Headers) -> str:
    """The address of the visitor, as the last proxy in front of this server saw it. An IPv6
    visitor may have a whole /56, so the limits count that."""
    given = headers.get("x-forwarded-for", "").rsplit(",", 1)[-1].strip()
    client = scope.get("client")
    text = given or (client[0] if client else "")
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return "unknown"
    if ip.version == 6 and ip.ipv4_mapped is None:
        return str(ipaddress.ip_network(f"{ip}/56", strict=False))
    return str(ip)


class Places:
    """How many things go on at once, in all and for each visitor address."""

    def __init__(self, most: int, each: int) -> None:
        self.most, self.each = most, each
        self.held: dict[str, int] = {}

    def free(self, who: str) -> bool:
        return sum(self.held.values()) < self.most and self.held.get(who, 0) < self.each

    @contextlib.contextmanager
    def hold(self, who: str) -> Iterator[None]:
        self.held[who] = self.held.get(who, 0) + 1
        try:
            yield
        finally:
            self.held[who] -= 1
            if not self.held[who]:
                del self.held[who]


class BodyRefused(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message, self.status = message, status


async def read_body(receive: Receive, into: IO[bytes], most: int, seconds: float) -> int:
    """Reads the whole body into a file. Raises BodyRefused when it is too large or too slow."""
    size = 0
    try:
        async with asyncio.timeout(seconds):
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    raise BodyRefused("The request stopped.", 400)
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > most:
                    raise BodyRefused("The request is too large.", 413)
                into.write(chunk)
                if not message.get("more_body"):
                    into.seek(0)
                    return size
    except TimeoutError:
        raise BodyRefused("The upload took too long, so please try again.", 408) from None


def replay(body: IO[bytes], receive: Receive) -> Receive:
    """The body again for the app, and then whatever the connection says next."""
    ended = False

    async def again() -> Message:
        nonlocal ended
        if ended:
            return await receive()
        chunk = body.read(256 * 1024)
        ended = len(chunk) < 256 * 1024
        return {"type": "http.request", "body": chunk, "more_body": not ended}

    return again


class Hosted(Guard):
    """Checks Host, Origin, the cookie and the limits, then hands over to the session's own app."""

    def __init__(
        self,
        services: Services,
        *,
        origins: tuple[str, ...],
        registry: str,
        downloads: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(self._dispatch, port=0, token="")
        self.origins = set(origins)
        self.hosts = {o.removeprefix("https://") for o in origins}
        self.services = services
        self.registry = registry
        self.clock = clock
        self.sessions: OrderedDict[str, Session] = OrderedDict()
        self.rates = Rates(clock)
        self.runs = Places(MAX_RUNS, MAX_RUNS_EACH_ADDRESS)
        self.uploads = Places(MAX_UPLOADS, MAX_UPLOADS_EACH_ADDRESS)
        self.calls = Places(MAX_SESSIONS, MAX_CALLS_EACH_ADDRESS)
        # One report at a time, because each one is work for the processor.
        self._reports = asyncio.Semaphore(1)
        self._front = build_app(services, HostedSettings(registry), max_total=MAX_TOTAL)
        # One entry is the "Other address" that a person types.
        companies = sum(p["id"] != "custom" for p in services.list_providers())
        offered = site.programs(downloads)
        self._programs = {f"{site.DOWNLOAD}/{p.path.name}": p.path for p in offered}
        self._pages = site.pages(companies, offered)
        self._pages[site.USE] = site.copilot((STATIC / "index.html").read_text(encoding="utf-8"))
        self._missing = site.missing()
        self._sweeper: asyncio.Task[None] | None = None

    async def _show(self, path: str, scope: Scope, receive: Receive, send: Send) -> None:
        """One page of the site. None of them holds anything of a visitor."""
        if path in self._programs:
            program = self._programs[path]
            file = FileResponse(
                program, media_type="application/octet-stream", filename=program.name
            )
            await file(scope, receive, send)
            return
        found = self._pages.get(path if path == "/" else path.rstrip("/"))
        page = Response(
            self._missing if found is None else found,
            404 if found is None else 200,
            {"cache-control": "no-cache"},
            "text/html; charset=utf-8",
        )
        await page(scope, receive, send)

    def _refused(self, headers: Headers, path: str) -> Response | None:
        if path == "/health":
            return None  # The health check of the container asks on 127.0.0.1.
        if headers.get("host", "").lower() not in self.hosts:
            return _problem("This address is not served here.", 403)
        origin = headers.get("origin")
        if origin is not None and origin not in self.origins:
            return _problem("Requests from other web pages are refused.", 403)
        if path.startswith("/api/") and headers.get("sec-fetch-site") not in (None, "same-origin"):
            return _problem("Requests from other web pages are refused.", 403)
        return None

    async def _dispatch(self, scope: Scope, receive: Receive, send: Send) -> None:
        path, method = scope["path"], scope["method"]
        if self._sweeper is None or self._sweeper.done():
            self._sweeper = asyncio.create_task(self._sweep())
        if not path.startswith("/api/"):
            if path != "/health" and not path.startswith("/static/") and method in ("GET", "HEAD"):
                await self._show(path, scope, receive, send)
            else:
                await self._front(scope, receive, send)
            return

        headers = Headers(scope=scope)
        who = visitor(scope, headers)
        # A browser always names the page behind a request that changes something.
        if method not in ("GET", "HEAD") and headers.get("origin") is None:
            await _problem("Requests from other web pages are refused.", 403)(scope, receive, send)
            return
        if not self.rates.allow("call", who):
            await self._slow_down(scope, receive, send)
            return
        self.drop_ended()
        name = cookie_parser(headers.get("cookie", "")).get(COOKIE, "")
        session = self.sessions.get(name) if _SESSION_ID.fullmatch(name) else None

        if path == "/api/forget" and method == "POST":
            if session is not None:
                self._end(name)
            gone = JSONResponse({"forgotten": True})
            gone.headers["set-cookie"] = _cookie("", 0)
            await gone(scope, receive, send)
            return
        if session is None:
            # Only the first call of a page makes a session, so an ended one is never replaced
            # in silence under a person who still has answers on the page.
            if path != "/api/info" or method != "GET":
                await _problem(ENDED, 401)(scope, receive, send)
                return
            if not self.rates.allow("session", who):
                await self._slow_down(scope, receive, send)
                return
            if len(self.sessions) >= MAX_SESSIONS and not self._make_room():
                await _problem("DOME Copilot is busy, so please try again later.", 503)(
                    scope, receive, send
                )
                return
            name, session = self._start(who)
            send = _with_cookie(send, _cookie(name, LIFE_SECONDS))

        session.used = self.clock()
        self.sessions.move_to_end(name)
        if path in COSTLY and not self.rates.allow(COSTLY[path], who):
            await self._slow_down(scope, receive, send)
            return
        is_run = path == "/api/runs" and method == "POST"
        if session.active >= MAX_CALLS_EACH_SESSION or not (is_run or self.calls.free(who)):
            await self._slow_down(scope, receive, send)
            return
        session.active += 1
        task = asyncio.current_task()
        session.tasks.add(task)
        try:
            if is_run:
                await self._run(session, who, scope, receive, send)
            else:
                with self.calls.hold(who):
                    await self._call(session, scope, receive, send)
        except BodyRefused as refused:
            await _problem(refused.message, refused.status)(scope, receive, send)
        finally:
            session.tasks.discard(task)
            session.active -= 1
            session.used = self.clock()

    async def _call(self, session: Session, scope: Scope, receive: Receive, send: Send) -> None:
        """Every call except a run: a small body, and an end after CALL_SECONDS."""
        path = scope["path"]
        answers = path in ("/api/export", "/api/registry/save")
        body = io.BytesIO()
        await read_body(receive, body, MAX_ANSWERS_BODY if answers else MAX_BODY, BODY_SECONDS)
        if answers and body.getvalue().count(b"\\n") > MAX_ANSWERS_LINES:
            raise BodyRefused("The answers have too many lines, so shorten them.", 413)
        turn = self._reports if path == "/api/export" else contextlib.nullcontext()
        started = False

        async def noting(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            async with asyncio.timeout(CALL_SECONDS):
                async with turn:
                    await session.app(scope, replay(body, receive), noting)
        except TimeoutError:
            if not started:
                raise BodyRefused("This took too long, so please try again.", 503) from None

    async def _run(
        self, session: Session, who: str, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """A run takes its place only once its files are here."""
        if not self.runs.free(who) or not self.uploads.free(who):
            raise BodyRefused(BUSY, 503)
        if not self.rates.allow("run", who):
            await self._slow_down(scope, receive, send)
            return
        # /tmp is held in memory on the server, so a paper is never written to a disk.
        with tempfile.TemporaryFile() as body:
            with self.uploads.hold(who):
                await read_body(receive, body, MAX_UPLOAD, UPLOAD_SECONDS)
            if not self.runs.free(who):
                raise BodyRefused(BUSY, 503)
            with self.runs.hold(who), contextlib.suppress(TimeoutError):
                async with asyncio.timeout(RUN_SECONDS):
                    await session.app(scope, replay(body, receive), send)

    async def _slow_down(self, scope: Scope, receive: Receive, send: Send) -> None:
        await _problem("Too many requests came from your network, so please wait a while.", 429)(
            scope, receive, send
        )

    def _start(self, who: str) -> tuple[str, Session]:
        store = HostedSettings(self.registry)
        now = self.clock()
        app = build_app(
            self.services, store, max_file=MAX_FILE, max_total=MAX_TOTAL, kept=KEPT_LOOKUPS
        )
        session = Session(app, store, who, now, now)
        name = secrets.token_urlsafe(32)
        self.sessions[name] = session
        return name, session

    def _end(self, name: str) -> None:
        session = self.sessions.pop(name)
        session.settings.forget()
        for task in list(session.tasks):
            task.cancel()

    def _make_room(self) -> bool:
        """Ends one idle session: first one that holds no key, and then one of the address that
        holds the most, when it holds more than its share. False when there is none."""
        idle = [(n, s) for n, s in self.sessions.items() if s.active == 0]
        for name, session in idle:
            if not session.settings.holds_secret():
                self._end(name)
                return True
        counts = Counter(s.who for s in self.sessions.values())
        who, most = counts.most_common(1)[0]
        for name, session in idle:
            if session.who == who and most > FAIR_SESSIONS:
                self._end(name)
                return True
        return False

    def drop_ended(self) -> None:
        now = self.clock()
        for name in [n for n, s in self.sessions.items() if s.over(now)]:
            self._end(name)

    async def _sweep(self) -> None:
        """Ends sessions on time also when nobody visits."""
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            self.drop_ended()


def _cookie(value: str, seconds: int) -> str:
    return f"{COOKIE}={value}; Path=/; Max-Age={seconds}; Secure; HttpOnly; SameSite=Strict"


def _with_cookie(send: Send, cookie: str) -> Send:
    async def sender(message: Message) -> None:
        if message["type"] == "http.response.start":
            message["headers"] = [*message.get("headers", []), (b"set-cookie", cookie.encode())]
        await send(message)

    return sender


def hosted_app(origins: str, services: Services | None = None) -> Hosted:
    """The app for the web, from DOME_COPILOT_PUBLIC_ORIGINS and DOME_COPILOT_REGISTRY_URL."""
    registry = os.environ.get(envnames.REGISTRY_URL, "").strip().rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9.-]+", registry):
        raise ValueError(f"{envnames.REGISTRY_URL} must be the https address of the Registry.")
    folder = os.environ.get(envnames.DOWNLOADS, "").strip()
    return Hosted(
        services or HostedServices(),
        origins=public_origins(origins),
        registry=registry,
        downloads=Path(folder) if folder else None,
    )
