"""The local server: the page, and the API it calls. See docs/local-api.md.

It listens on 127.0.0.1 unless DOME_COPILOT_HOST says otherwise, which only Docker does.

Another web page open in the same browser must not be able to drive this server. Three checks stop
it, on every request:

- `Host` must be this server's own address, which defeats DNS rebinding.
- `Origin`, when the browser sends one, must be this server's own address.
- Every API call carries the start-up token in `X-Dome-Token`. The token is made at random when the
  server starts and is put in the address that the command line opens, after `#`, so the browser
  never sends it to any server. The page reads it from there. `/health` alone needs no token.

The pages around the Copilot page, Home, About and Download, are the same as on the website, hold
nothing of the person, and need no token either. Only the API does.
"""

import asyncio
import base64
import contextlib
import hmac
import json
import logging
import os
import re
import secrets
import socket
import threading
import webbrowser
from collections import OrderedDict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from starlette.datastructures import Headers, UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import envnames
from ..core import modes
from ..resources import data
from . import labels, report
from .services import (
    NULL_TEXT,
    PATHS,
    PUBLICATION_FIELDS,
    Answer,
    ModelChoice,
    Resolved,
    RunInfo,
    RunRequest,
    ServiceError,
    Services,
)
from .settings import MAX_CAP, MIN_CAP, BadSettings, SettingsStore

log = logging.getLogger("dome_copilot.server")

# Through importlib.resources, as every file that ships with the app, so a frozen app finds it.
STATIC = Path(str(data("server", "static")))
MB = 1024 * 1024
MAX_FILE = 20 * MB
MAX_TOTAL = 200 * MB
MAX_FILES = 50
# Room for the form fields and the multipart framing around the files.
MAX_FRAMING = 1 * MB
MAX_JSON = 2 * MB
MAX_VALUE = 20_000
MAX_QUOTE = 2_000
MAX_SHORT = 500
KEPT_LOOKUPS = 10
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TOKEN_HEADER = "x-dome-token"  # noqa: S105 - a header name

SECURITY_HEADERS = [
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
        b"font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
        b"form-action 'self'; frame-ancestors 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]


class Guard:
    """Checks Host, Origin and the start-up token before anything else runs."""

    def __init__(self, app: ASGIApp, *, port: int, token: str) -> None:
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}
        self.token = token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # No websockets.
        headers = Headers(scope=scope)
        refused = self._refused(headers, scope["path"])
        if refused is not None:
            await refused(scope, receive, send)
            return

        fresh = scope["path"] == "/" or scope["path"].startswith("/api/")
        started = False

        async def send_safely(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                dropped = {b"server", b"cache-control"} if fresh else {b"server"}
                message["headers"] = [
                    *[h for h in message.get("headers", []) if h[0].lower() not in dropped],
                    *SECURITY_HEADERS,
                    *([(b"cache-control", b"no-store")] if fresh else []),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_safely)
        except Exception as error:
            # Starlette sends its 500 and then raises again, and the server would log the
            # traceback with the message, which could hold a key or paper text. The type only.
            log.error("request failed with %s", _fault_name(error))
            if not started:
                failed = _problem("Something went wrong, so please try again.", 500)
                await failed(scope, receive, send_safely)

    def _refused(self, headers: Headers, path: str) -> Response | None:
        if headers.get("host", "") not in self.hosts:
            return _problem("This address is not served here.", 403)
        origin = headers.get("origin")
        if origin is not None and origin not in self.origins:
            return _problem("Requests from other web pages are refused.", 403)
        if path == "/health" or not path.startswith("/api/"):
            return None
        if headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return _problem("Requests from other web pages are refused.", 403)
        given = headers.get(TOKEN_HEADER, "").encode("latin-1", "replace")
        if not hmac.compare_digest(given, self.token):
            return _problem(
                "Open DOME Copilot from the address that the command line gave you.", 401
            )
        return None


def _problem(message: str, status: int) -> JSONResponse:
    return JSONResponse({"detail": message}, status, headers={"cache-control": "no-store"})


def _text(data: dict[str, Any], name: str, most: int = MAX_SHORT, *, needed: bool = False) -> str:
    value = data.get(name, "")
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > most:
        raise ServiceError(f"{name} must be text of up to {most} characters.")
    value = value.strip()
    if needed and not value:
        raise ServiceError(f"Add the {name}.")
    return value


async def _json(request: Request) -> dict[str, Any]:
    length = request.headers.get("content-length", "")
    if length.isdecimal() and int(length[:20]) > MAX_JSON:
        raise ServiceError("The request is too large.", 413)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_JSON:
            raise ServiceError("The request is too large.", 413)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise ServiceError("The request is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ServiceError("The request must be a JSON object.")
    return data


def _answers(data: dict[str, Any]) -> list[Answer]:
    given = data.get("answers")
    if not isinstance(given, list) or len(given) > len(PATHS):
        raise ServiceError("answers must be a list of up to 21 answers.")
    seen: set[str] = set()
    out: list[Answer] = []
    for item in given:
        if not isinstance(item, dict) or item.get("path") not in PATHS or item["path"] in seen:
            raise ServiceError("Each answer needs one of the 21 paths, once.")
        seen.add(item["path"])
        quote = item.get("quote")
        page = item.get("page")
        document = item.get("document", 0)
        if quote is not None and (not isinstance(quote, str) or len(quote) > MAX_QUOTE):
            raise ServiceError(f"The quote for {item['path']} is too long.")
        if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 0):
            raise ServiceError(f"The page for {item['path']} must be a number.")
        if not isinstance(document, int) or isinstance(document, bool) or document < 0:
            raise ServiceError(f"The document for {item['path']} must be a number.")
        out.append(
            Answer(
                path=item["path"],
                value=_text(item, "value", MAX_VALUE),
                quote=quote or None,
                page=page or None,
                document=document,
                quote_verified=item.get("quoteVerified") is True,
                edited=item.get("edited") is True,
            )
        )
    return out


def _cap(data: dict[str, Any], store: SettingsStore) -> int | None:
    """The context limit for Ollama: given with the request, else the saved one, else none."""
    given = data.get("contextCap")
    if given is None or given == "":
        saved = store.get("contextCap")
        return saved if isinstance(saved, int) else None
    if isinstance(given, str) and given.strip().isdecimal():
        given = int(given.strip()[:9])
    if isinstance(given, bool) or not isinstance(given, int) or not MIN_CAP <= given <= MAX_CAP:
        raise ServiceError(f"The context limit is a whole number of tokens from {MIN_CAP}.")
    return given


def _publication(data: dict[str, Any]) -> dict[str, str]:
    given = data.get("publication") or {}
    if not isinstance(given, dict):
        raise ServiceError("publication must be an object.")
    return {k: _text(given, k, 2_000) for k in PUBLICATION_FIELDS if k in given}


def _notes(given: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(given, list):
        return ()
    kept = []
    for item in given[:50]:
        if not isinstance(item, dict):
            continue
        note = {
            k: str(item[k])[:MAX_SHORT]
            for k in ("code", "kind", "message", "reason")
            if isinstance(item.get(k), str)
        }
        if isinstance(item.get("paths"), list):
            note["paths"] = [p for p in item["paths"] if p in PATHS]
        if isinstance(item.get("page"), int):
            note["page"] = item["page"]
        kept.append(note)
    return tuple(kept)


def _run_info(data: dict[str, Any]) -> RunInfo:
    given = data.get("run") or {}
    if not isinstance(given, dict):
        raise ServiceError("run must be an object.")
    return RunInfo(
        provider=_text(given, "provider"),
        model=_text(given, "model"),
        prompt_version=_text(given, "promptVersion"),
        warnings=_notes(given.get("warnings")),
        reviews=_notes(given.get("reviews")),
    )


def _slug(publication: dict[str, str]) -> str:
    base = publication.get("doi") or publication.get("pmcid") or publication.get("title") or "paper"
    slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:60]
    return slug or "paper"


def _version() -> str:
    try:
        from .. import __version__
    except ImportError:
        return "0"
    return str(__version__)


def _fault_name(error: BaseException) -> str:
    """The type of a fault for the log. A missing module also gives its name, which holds no key or
    paper text and points straight at a fault of the app build."""
    if isinstance(error, ImportError) and isinstance(error.name, str):
        name = error.name if all(part.isidentifier() for part in error.name.split(".")) else "?"
        return f"{type(error).__name__} ({name})"
    return type(error).__name__


class _RunResponse(StreamingResponse):
    """Stops the run whenever the response ends. The generator alone would not, when the request
    is cancelled while it waits for a slow reader."""

    def __init__(self, content: Any, task: asyncio.Future[None], **more: Any) -> None:
        super().__init__(content, **more)
        self._run = task

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._run.cancel()


def create_app(
    services: Services,
    *,
    token: str,
    port: int,
    settings: SettingsStore | None = None,
    max_file: int = MAX_FILE,
    max_total: int = MAX_TOTAL,
) -> ASGIApp:
    """The pages and the API, behind the guard. `port` is the port the server listens on."""
    store = settings if settings is not None else SettingsStore()
    app = build_app(services, store, max_file=max_file, max_total=max_total)
    return Guard(LocalSite(app, services), port=port, token=token)


class LocalSite:
    """The pages of the website on a person's own computer: Home, About, Download and the Copilot
    page at /use, with the menu and footer. The API, /static and /health go on to the app."""

    def __init__(self, app: ASGIApp, services: Services) -> None:
        self.app = app
        self.services = services
        self.pages: dict[str, str] = {}
        self.missing = ""

    def _build(self) -> None:
        """Made at the first page asked for, so that a fault in the catalogue shows as a 500."""
        from . import site

        companies = sum(p.get("id") != "custom" for p in self.services.list_providers())
        pages = site.pages(companies, [], local=True, version=_version())
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        pages[site.USE] = site.copilot(page, local=True)
        self.missing = site.missing(local=True)
        self.pages = pages

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or scope["method"] not in ("GET", "HEAD")
            or path == "/health"
            or path.startswith(("/api/", "/static/"))
        ):
            await self.app(scope, receive, send)
            return
        if not self.pages:
            self._build()
        found = self.pages.get(path if path == "/" else path.rstrip("/"))
        page = Response(
            self.missing if found is None else found,
            404 if found is None else 200,
            {"cache-control": "no-cache"},
            "text/html; charset=utf-8",
        )
        await page(scope, receive, send)


def build_app(
    services: Services,
    store: SettingsStore,
    *,
    max_file: int = MAX_FILE,
    max_total: int = MAX_TOTAL,
    kept: int = KEPT_LOOKUPS,
) -> ASGIApp:
    """The page and the API with no guard, for one person. Never serve it without one."""
    store.provider_ids = lambda: [str(p.get("id", "")) for p in services.list_providers()]
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lookups: OrderedDict[str, Resolved] = OrderedDict()
    # A run being started holds a plain future until its task exists, so two starts at once
    # cannot both pass the check below.
    runs: dict[str, asyncio.Future[None]] = {}

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, error: ServiceError) -> Response:
        if error.entry_id:
            return JSONResponse(
                {"detail": error.message, "id": error.entry_id},
                error.status,
                headers={"cache-control": "no-store"},
            )
        return _problem(error.message, error.status)

    @app.exception_handler(BadSettings)
    async def bad_settings(_: Request, error: BadSettings) -> Response:
        return _problem(error.message, 400)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException) -> Response:
        messages = {404: "There is nothing at this address.", 405: "This method is not allowed."}
        return _problem(
            messages.get(error.status_code, "The request could not be read."), error.status_code
        )

    @app.exception_handler(Exception)
    async def failed(_: Request, error: Exception) -> Response:
        # The type only. A message could hold a key or paper text.
        log.error("request failed with %s", _fault_name(error))
        return _problem("Something went wrong, so please try again.", 500)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        """For the Docker health check and the smoke test. The only route with no token."""
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    async def page() -> Response:
        return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")

    def provider_for(provider: str) -> dict[str, Any]:
        found = next((p for p in services.list_providers() if p.get("id") == provider), None)
        if found is None:
            raise ServiceError("Pick a provider from the list.")
        return found

    def choice_from(data: dict[str, Any], *, model_needed: bool) -> ModelChoice:
        provider = provider_for(_text(data, "provider", 64, needed=True))
        base_url = _text(data, "baseUrl") or str(provider.get("base_url") or "")
        if base_url and not re.match(r"^https?://", base_url):
            raise ServiceError("An address starts with https:// or http://.")
        # A key typed for this request comes first, then the saved one, then the environment.
        given_key = _text(data, "key", 512)
        key = given_key or store.key_for(provider["id"])
        # Some services list their models to anyone, so the key can wait until one is called.
        keyless = not model_needed and provider.get("open_list")
        if provider.get("key") == "required" and not key and not keyless:
            raise ServiceError(f"Add your {provider.get('label', 'provider')} key.")
        return ModelChoice(
            provider=provider["id"],
            model=_text(data, "model", 200, needed=model_needed),
            base_url=base_url,
            key=key,
            cap=_cap(data, store) if provider.get("adapter") == "ollama" else None,
        )

    @app.get("/api/info")
    async def info() -> dict[str, Any]:
        return {
            "version": _version(),
            "demo": bool(getattr(services, "demo", False)),
            "hosted": bool(getattr(services, "hosted", False)),
            "limits": {
                "fileMb": max_file // MB,
                "totalMb": max_total // MB,
                "files": MAX_FILES,
            },
            "nullText": NULL_TEXT,
            "sections": labels.sections(),
        }

    @app.get("/api/providers")
    async def providers() -> dict[str, Any]:
        return {"providers": services.list_providers()}

    @app.post("/api/models")
    async def models(request: Request) -> dict[str, Any]:
        choice = choice_from(await _json(request), model_needed=False)
        names = await services.list_models(choice.provider, choice.base_url, choice.key)
        return {"models": [n for n in names if isinstance(n, str)][:500]}

    @app.post("/api/probe")
    async def probe(request: Request) -> dict[str, Any]:
        choice = choice_from(await _json(request), model_needed=True)
        return (await services.probe(choice)).public()

    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        return store.public()

    @app.put("/api/settings")
    async def put_settings(request: Request) -> dict[str, Any]:
        return store.update(await _json(request))

    @app.post("/api/resolve")
    async def resolve(request: Request) -> dict[str, Any]:
        identifier = _text(await _json(request), "identifier", 200, needed=True)
        found = await services.resolve(identifier)
        lookup = secrets.token_urlsafe(12)
        lookups[lookup] = found
        while len(lookups) > kept:
            lookups.popitem(last=False)
        return {
            "id": lookup,
            "publication": {k: found.publication.get(k, "") for k in PUBLICATION_FIELDS},
            "fullText": bool(found.text),
            "characters": len(found.text or ""),
            "licence": found.licence,
            "licenceUrl": found.licence_url,
            "openAccess": found.open_access,
            "openPdf": found.open_pdf,
            "source": found.source,
        }

    @app.post("/api/paper-pdf")
    async def paper_pdf(request: Request) -> Response:
        """The open PDF of a paper found by /api/resolve, for the page to add as the paper. It is
        held in memory only, and sent as the PDF that the person chose would be."""
        found = lookups.get(_text(await _json(request), "id", 64, needed=True))
        if found is None:
            raise ServiceError("Find the paper again, because its details are no longer held.", 410)
        if not found.open_pdf:
            raise ServiceError("This paper has no open PDF to download, so add it yourself.", 409)
        data = await services.paper_pdf(found)
        if len(data) > max_file or not data.startswith(b"%PDF-"):
            raise ServiceError("The PDF could not be downloaded, so add it yourself.", 502)
        pmcid = found.publication.get("pmcid", "")
        name = pmcid if re.fullmatch(r"PMC\d{1,9}", pmcid) else "paper"
        return Response(
            data,
            media_type="application/pdf",
            headers={
                "content-disposition": f'attachment; filename="{name}.pdf"',
                "cache-control": "no-store",
            },
        )

    async def read_files(files: list[UploadFile]) -> list[bytes]:
        if len(files) > MAX_FILES:
            raise ServiceError(f"Add at most {MAX_FILES} files.", 413)
        out: list[bytes] = []
        total = 0
        for number, upload in enumerate(files):
            which = "The paper" if number == 0 else f"Supplement {number}"
            size = upload.size if upload.size is not None else 0
            if size > max_file:
                raise ServiceError(f"{which} is larger than {max_file // MB} MB.", 413)
            total += size
            if total > max_total:
                raise ServiceError(f"The files are larger than {max_total // MB} MB together.", 413)
            data = await upload.read(max_file + 1)
            if len(data) > max_file:
                raise ServiceError(f"{which} is larger than {max_file // MB} MB.", 413)
            if b"%PDF-" not in data[:1024]:
                raise ServiceError(f"{which} is not a PDF.", 415)
            out.append(data)
        return out

    @app.post("/api/runs")
    async def start(request: Request) -> Response:
        length = request.headers.get("content-length", "")
        if not length.isdecimal():
            raise ServiceError("Send the files with their length.", 411)
        if int(length[:20]) > max_total + MAX_FRAMING:
            raise ServiceError(f"The files are larger than {max_total // MB} MB together.", 413)
        kind = request.headers.get("content-type", "")
        if not kind.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
            raise ServiceError("Send the run as a form.", 415)
        if any(not task.done() for task in runs.values()):
            raise ServiceError("A run is still going, so wait for it or cancel it.", 409)
        # Held before the first await, so a second start sees it.
        run_id = secrets.token_urlsafe(12)
        starting: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        runs[run_id] = starting
        try:
            return await begin(request, run_id, starting)
        except BaseException:
            if runs.get(run_id) is starting:
                del runs[run_id]
            starting.cancel()
            raise

    async def begin(request: Request, run_id: str, starting: asyncio.Future[None]) -> Response:
        form = await request.form(max_files=MAX_FILES + 1, max_fields=20, max_part_size=64 * 1024)
        try:
            fields = {k: v for k, v in form.multi_items() if isinstance(v, str)}
            files = [v for k, v in form.multi_items() if k == "pdf" and not isinstance(v, str)]
            choice = choice_from(fields, model_needed=True)
            mode = modes.of(fields.get("mode") or fields.get("pipeline") or "large")
            if mode is None:
                raise ServiceError("The mode is large, small or short-context.")
            pdfs = await read_files(files)
        finally:
            await form.close()
        found = lookups.get(fields.get("resolved", ""))
        if fields.get("resolved") and found is None:
            raise ServiceError("Find the paper again, because its details are no longer held.", 410)
        if not pdfs and not (found and found.text):
            raise ServiceError("Add the PDF of the paper, or an identifier with open full text.")
        if starting.cancelled():
            raise ServiceError("The run was cancelled before it started.", 409)
        job = RunRequest(
            run_id=run_id,
            choice=choice,
            mode=mode.id,
            pdfs=pdfs,
            text=None if pdfs else found.text if found else None,
            title=(found.publication.get("title") if found else None) or None,
            publication=dict(found.publication) if found else None,
        )
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def emit(event: dict[str, Any]) -> None:
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                return
            if event["type"] == "started":
                event = {**event, "runId": run_id}
            await queue.put(event)

        async def work() -> None:
            try:
                await services.start_run(job, emit)
            except ServiceError as error:
                await queue.put(
                    {"type": "error", "code": "internal", "message": error.message, "fatal": True}
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("run failed with %s", type(error).__name__)
                await queue.put(
                    {
                        "type": "error",
                        "code": "internal",
                        "message": (
                            "Something went wrong and nothing was saved, so please try again."
                        ),
                        "fatal": True,
                    }
                )
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(work())
        runs[run_id] = task
        task.add_done_callback(lambda _: runs.pop(run_id, None))
        starting.cancel()

        async def lines() -> Any:
            try:
                while True:
                    event = await queue.get()
                    if event is None:
                        return
                    yield json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
            finally:
                # The page went away or the run ended: either way nothing is left running.
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

        return _RunResponse(
            lines(),
            task,
            media_type="application/x-ndjson",
            headers={"x-run-id": run_id, "cache-control": "no-store"},
        )

    @app.post("/api/runs/cancel")
    async def cancel(request: Request) -> dict[str, Any]:
        wanted = _text(await _json(request), "runId", 64)
        chosen = [r for r in list(runs) if not wanted or r == wanted]
        for run_id in chosen:
            runs[run_id].cancel()
        for run_id in chosen:
            await services.cancel(run_id)
        return {"cancelled": bool(chosen)}

    @app.post("/api/export")
    async def export(request: Request) -> dict[str, Any]:
        data = await _json(request)
        publication = _publication(data)
        answers = _answers(data)
        run = _run_info(data)
        done = await services.export(answers, publication, run)
        # The evidence stays in the answer for any caller, though the page offers only the files.
        pdf = await asyncio.to_thread(report.pdf, answers, publication, run)
        name = f"dome-{_slug(publication)}"
        return {
            "entry": done.entry,
            "evidence": done.evidence,
            "report": base64.b64encode(pdf).decode("ascii"),
            "table": report.table(answers),
            "files": {
                "entry": f"{name}.json",
                "report": f"{name}-report.pdf",
                "table": f"{name}.tsv",
            },
        }

    def registry_address(data: dict[str, Any]) -> str:
        address = store.registry_for(_text(data, "registryUrl"))
        if not re.match(r"^https?://", address):
            raise ServiceError("Add the address of the Registry in Settings.")
        return address.rstrip("/")

    def registry_token() -> str:
        token = store.registry_token()
        if not token:
            raise ServiceError("Add your Registry token, which you make on your account page.")
        return token

    @app.post("/api/registry/test")
    async def registry_test(request: Request) -> dict[str, Any]:
        address = registry_address(await _json(request))
        check = await services.registry_test(address, registry_token())
        return {
            "ok": check.ok,
            "message": check.message,
            "account": check.account,
            "expires": check.expires,
            "tokenUrl": f"{address}/account#tokens",
        }

    def entry_id_given(data: dict[str, Any]) -> bool:
        return isinstance(data.get("entryId"), str) and bool(data["entryId"].strip())

    @app.post("/api/registry/save")
    async def registry_save(request: Request) -> dict[str, Any]:
        data = await _json(request)
        address = registry_address(data)
        publication = _publication(data)
        if not entry_id_given(data) and not any(
            publication.get(k) for k in ("title", "doi", "pmid", "pmcid")
        ):
            raise ServiceError(
                "Add the title of the paper under The paper on this screen, then save again."
            )
        entry_id = _text(data, "entryId", 64) or None
        if entry_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", entry_id):
            raise ServiceError("entryId is the id of a draft, so save again without it.")
        saved = await services.registry_save(
            address,
            registry_token(),
            _answers(data),
            publication,
            _run_info(data),
            entry_id=entry_id,
        )
        return {"id": saved.entry_id, "url": saved.url, "message": saved.message}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def default_services(demo: bool = False) -> Services:
    """The real services, or with `demo` the stand-in that calls no model."""
    if demo:
        from .fakes import FakeServices

        print("DOME Copilot is running as a demonstration, so no model is called.")
        return FakeServices(delay=0.15)
    from .wiring import RealServices

    return RealServices()


def _listen(host: str, port: int, *, fall_back: bool) -> socket.socket:
    """A socket on `host` and `port`. With `fall_back`, a busy port gives way to a free one."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
    except OSError:
        if not fall_back:
            sock.close()
            raise
        sock.bind((host, 0))
    return sock


def serve(
    open_browser: bool = True,
    port: int | None = None,
    *,
    host: str | None = None,
    services: Services | None = None,
    settings: SettingsStore | None = None,
    demo: bool = False,
) -> None:
    """Starts the server and opens the page. Returns when the server stops.

    `host` comes from `DOME_COPILOT_HOST` when not given, and is 127.0.0.1 by default. Docker sets
    0.0.0.0 so that the published port reaches it. `port` comes from `DOME_COPILOT_PORT` when not
    given, and is 8765 by default, with a free port in its place when 8765 is busy. An explicit 0
    picks a free port. Whatever the host, the page is opened and accepted only as
    `127.0.0.1:<port>` or `localhost:<port>`.
    """
    import uvicorn

    host = host or os.environ.get(envnames.HOST) or DEFAULT_HOST
    from_env = os.environ.get(envnames.PORT)
    if port is None and from_env:
        if not from_env.isdecimal() or int(from_env) > 65535:
            raise ValueError("DOME_COPILOT_PORT must be a port number from 0 to 65535.")
        port = int(from_env)
    chosen_default = port is None
    origins = os.environ.get(envnames.PUBLIC_ORIGINS, "").strip()
    sock = _listen(host, DEFAULT_PORT if port is None else port, fall_back=chosen_default)
    chosen = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    app: ASGIApp
    if origins:
        from .hosted import hosted_app

        app = hosted_app(origins)
    else:
        app = create_app(
            services or default_services(demo), token=token, port=chosen, settings=settings
        )
    address = f"http://127.0.0.1:{chosen}/use#token={token}"
    # No websockets: the guard refuses them, so uvicorn need not load a websocket library.
    config = uvicorn.Config(
        app,
        log_level="warning",
        access_log=False,
        server_header=False,
        date_header=False,
        ws="none",
    )
    server = uvicorn.Server(config)

    def opener() -> None:
        for _ in range(200):
            if server.started:
                webbrowser.open(address)
                return
            threading.Event().wait(0.05)

    if origins:
        print(f"DOME Copilot runs in hosted mode for {origins}", flush=True)
        server.run(sockets=[sock])
        return
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"DOME Copilot listens on {host}, so keep the port closed to other computers.")
    print(f"DOME Copilot is at {address}")
    # Flushed, so the address shows at once in a log or a service manager too.
    print("Keep this window open while you use it, and press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Thread(target=opener, daemon=True).start()
    server.run(sockets=[sock])
