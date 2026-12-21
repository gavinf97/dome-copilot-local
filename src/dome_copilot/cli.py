"""The `dome-copilot` command.

    dome-copilot serve [--port N] [--host HOST] [--no-browser]
    dome-copilot run (PAPER.pdf | DOI | PMID | PMCID) [SUPPLEMENT.pdf ...]
        (--provider ID | --base-url URL) --model NAME [--id DOI] [--no-publication]
    dome-copilot providers list [--local]
    dome-copilot providers models ID [--base-url URL]
    dome-copilot providers test ID --model NAME [--base-url URL] [--key-env VAR]
    dome-copilot mcp
    dome-copilot validate entry.json [--evidence evidence.json]
    dome-copilot save-draft entry.json --evidence evidence.json [--registry URL] [--dry-run]

Exit codes: 0 done, 1 the entry does not fit DOME schema v1.0.0, 2 a bad request, 3 not a machine
learning paper, 4 a fault of the model or provider, 5 a fault of the Registry, 6 a run that saved
its files but has no answer with a quote found in the paper, 130 cancelled.

Each command is a function that adds its own subparser and sets `handler`, and is listed in
COMMANDS. A handler takes the parsed arguments and returns the exit code.

The modules that do the work are imported inside the handlers, so that `--pdf-worker` and
`--version` start quickly.
"""

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from . import __version__, envnames

# A frozen app starts itself again with this first argument to read a PDF. See core/pdf.py.
PDF_WORKER = "--pdf-worker"
KEY_ENV = envnames.KEY
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")

DONE = 0
NOT_VALID = 1
BAD_REQUEST = 2
NOT_ML = 3
MODEL_FAULT = 4
REGISTRY_FAULT = 5
# The run finished and its files were saved, but no answer has a quote found in the paper.
DRAFT_UNUSABLE = 6
CANCELLED = 130

# Fatal error codes of a run that come from the files given, not from the model.
INPUT_CODES = frozenset({"bad_pdf", "no_text", "too_long"})


def say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _add_serve(commands: Any) -> None:
    found = commands.add_parser(
        "serve",
        allow_abbrev=False,
        help="Open Copilot in your browser.",
        description=(
            "Start DOME Copilot on this computer and open it in your browser. It listens on "
            f"127.0.0.1, port 8765, or a free port when 8765 is busy. {envnames.HOST} and "
            f"{envnames.PORT} set them when --host and --port are not given."
        ),
        epilog="Keep the window open while you use it, and press Ctrl+C to stop.",
    )
    found.add_argument(
        "--port", type=int, metavar="N", help="the port to listen on, 0 for any free port"
    )
    found.add_argument(
        "--host", metavar="HOST", help="the address to listen on, 127.0.0.1 if not given"
    )
    found.add_argument(
        "--no-browser", action="store_true", help="print the address but do not open it"
    )
    found.add_argument(
        "--demo", action="store_true", help="show the page with invented answers and no model"
    )
    found.set_defaults(handler=_serve)


def _add_run(commands: Any) -> None:
    found = commands.add_parser(
        "run",
        allow_abbrev=False,
        help="Draft a DOME entry from a paper.",
        description=(
            "Draft a DOME entry from a paper. Choose the model service with --provider, one of "
            "`dome-copilot providers list`, or type its address with --base-url, or both for an "
            "entry that runs at another address. The key is read from the environment variable "
            "named by --key-env. Without it, a --provider key saved by the page comes first, then "
            f"DOME_COPILOT_KEY_<ID> in the environment or a .env file, then {KEY_ENV}. A key is "
            "never read from the command line, so that it stays out of your shell history. The "
            "title, authors, journal, year and identifiers of the paper are looked up from its "
            "DOI, PMID or PMCID: the one given as the paper or with --id, or else one printed on "
            "its first pages. Exit "
            "codes: 0 done, 2 a bad request, 3 not a machine learning paper, 4 a fault of the "
            "model or provider, 6 saved but no answer has a quote found in the paper, 130 "
            "cancelled."
        ),
        epilog=(
            "A model on your own computer or network may take 3 hours a run and 30 minutes a "
            "call, and any other model 20 minutes and 5. Set DOME_COPILOT_RUN_SECONDS and "
            "DOME_COPILOT_CALL_SECONDS to change that."
        ),
    )
    found.add_argument(
        "pdfs",
        nargs="*",
        metavar="PAPER",
        help=(
            "the PDF of the paper, or its DOI, PMID or PMCID to read its open full text, then any "
            "supplements as PDFs"
        ),
    )
    found.add_argument(
        "--id",
        dest="paper_id",
        metavar="ID",
        help="the DOI, PMID or PMCID of the paper, to look up its title, authors and journal",
    )
    found.add_argument(
        "--no-publication",
        action="store_true",
        help="leave the title, authors, journal, year and identifiers empty",
    )
    found.add_argument("--provider", metavar="ID", help="the id of a provider in the list")
    found.add_argument("--base-url", metavar="URL", help="the address of the model")
    found.add_argument("--model", required=True, metavar="NAME", help="the name of the model")
    found.add_argument("--key-env", metavar="VAR", help="the environment variable with the key")
    found.add_argument(
        "--context-limit",
        type=int,
        metavar="TOKENS",
        help="for Ollama, the most context it may use, if it runs out of memory",
    )
    found.add_argument(
        "--mode",
        "--pipeline",
        dest="mode",
        choices=("large", "small", "short-context", "1", "2", "3"),
        default="large",
        help="how Copilot drafts: large (the usual choice), small or short-context; the old "
        "pipeline numbers 2, 1 and 3 still work",
    )
    found.add_argument(
        "--out",
        type=Path,
        default=Path("entry.json"),
        metavar="FILE",
        help="where to save the entry, entry.json if not given",
    )
    found.add_argument(
        "--evidence", type=Path, metavar="FILE", help="where to save the quotes and their pages"
    )
    found.add_argument(
        "--events", type=Path, metavar="FILE", help="where to save every event, one to a line"
    )
    found.add_argument(
        "--max-cost-usd",
        type=float,
        metavar="N",
        help="stop at N US dollars, for a model with a known price",
    )
    found.add_argument("--thinking", action="store_true", help="let the model think first")
    found.set_defaults(handler=_run)


def _add_validate(commands: Any) -> None:
    found = commands.add_parser(
        "validate",
        allow_abbrev=False,
        help="Check an entry against DOME schema v1.0.0.",
        description=(
            "Check an entry against DOME schema v1.0.0, and with --evidence say how many fields "
            "have an answer and how many of those have a quote found in the paper. Exits 0 when "
            "it fits, 1 if not, 2 when a file cannot be read."
        ),
    )
    found.add_argument("entry", type=Path, metavar="ENTRY.json")
    found.add_argument(
        "--evidence", type=Path, metavar="FILE", help="the quotes and pages that `run` saved"
    )
    found.set_defaults(handler=_validate)


def _add_save_draft(commands: Any) -> None:
    found = commands.add_parser(
        "save-draft",
        allow_abbrev=False,
        help="Save a draft to DOME Registry.",
        description=(
            "Save an entry made by `dome-copilot run` to DOME Registry as a draft, which you then "
            "check and submit on the website. A token cannot submit. The token is read from "
            f"{envnames.REGISTRY_TOKEN} only, so that it stays out of your shell history. Exit "
            "codes: 0 saved, 1 the entry does not fit DOME schema v1.0.0, 2 a bad request, 5 the "
            "Registry refused or did not answer."
        ),
        epilog=(
            "Blank answers are not sent, so an earlier draft of the field stays. Answers that a "
            "person wrote or accepted on the website are left as they are."
        ),
    )
    found.add_argument("entry", type=Path, metavar="ENTRY.json")
    found.add_argument(
        "--evidence", type=Path, metavar="FILE", help="the quotes and pages that `run` saved"
    )
    found.add_argument(
        "--registry",
        metavar="URL",
        help=f"the address of the Registry, {envnames.REGISTRY_URL} if not given",
    )
    found.add_argument(
        "--entry-id",
        metavar="ID",
        help="fill this draft of yours in place of making a new one, as save-draft printed it",
    )
    found.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="make a new draft even when the Registry already has an entry for the paper",
    )
    found.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be sent, and send nothing",
    )
    found.set_defaults(handler=_save_draft)


def _add_providers(commands: Any) -> None:
    found = commands.add_parser(
        "providers",
        allow_abbrev=False,
        help="List the model providers Copilot knows, their models, or test one.",
        description=(
            "The model providers in providers.yml. A key is read from the keyring where the page "
            "saved it, then from DOME_COPILOT_KEY_<ID> in the environment or a .env file, and "
            "never from the command line. Exit codes: 0 done, 2 a bad request, 4 a fault of the "
            "model or provider."
        ),
    )
    actions = found.add_subparsers(dest="action", metavar="ACTION", required=True)
    listed = actions.add_parser(
        "list", allow_abbrev=False, help="list the providers", description="List the providers."
    )
    listed.add_argument(
        "--local", action="store_true", help="only the ones that run on your own computer"
    )
    listed.set_defaults(handler=_providers_list)
    models = actions.add_parser(
        "models",
        allow_abbrev=False,
        help="list the models of a provider",
        description="Ask a provider which models it has now.",
    )
    models.add_argument("provider", metavar="ID", help="the id of the provider")
    models.add_argument("--base-url", metavar="URL", help="another address for it")
    models.set_defaults(handler=_providers_models, key_env=None)
    tested = actions.add_parser(
        "test",
        allow_abbrev=False,
        help="send one short question to a model",
        description=(
            "Send one short question to a model and say whether it answers, how it gives JSON "
            "and how much context it takes. On a paid service this costs a few hundred tokens."
        ),
    )
    tested.add_argument("provider", metavar="ID", help="the id of the provider")
    tested.add_argument("--model", required=True, metavar="NAME", help="the name of the model")
    tested.add_argument("--base-url", metavar="URL", help="another address for it")
    tested.add_argument("--key-env", metavar="VAR", help="the environment variable with the key")
    tested.set_defaults(handler=_providers_test)


def _add_mcp(commands: Any) -> None:
    found = commands.add_parser(
        "mcp",
        allow_abbrev=False,
        help="Offer Copilot to an AI assistant as an MCP server.",
        description=(
            "Run the Copilot tools as an MCP server on stdin and stdout, for an AI assistant that "
            "starts it. It needs the mcp extra: pip install 'dome-copilot-local[mcp]'. See "
            "docs/mcp.md."
        ),
    )
    found.set_defaults(handler=_mcp)


COMMANDS: list[Callable[[Any], None]] = [
    _add_serve,
    _add_run,
    _add_validate,
    _add_save_draft,
    _add_providers,
    _add_mcp,
]


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(
        prog="dome-copilot",
        allow_abbrev=False,
        description="Draft a DOME entry from a paper with the model of your choice.",
    )
    found.add_argument("--version", action="version", version=f"dome-copilot {__version__}")
    commands = found.add_subparsers(dest="command", metavar="COMMAND")
    for add in COMMANDS:
        add(commands)
    return found


def _double_clicked() -> bool:
    """The Windows program with no command, as when a person opens it from a folder."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == [PDF_WORKER]:
        # Before anything else is imported, so the reader starts quickly and loads little.
        from .core import pdfworker

        return pdfworker.main(args[1:])
    found = parser()
    chosen = found.parse_args(args)
    if chosen.command is None and _double_clicked():
        chosen = found.parse_args(["serve"])
    if chosen.command is None:
        found.print_help()
        return DONE
    return chosen.handler(chosen)


def _mcp(_: argparse.Namespace) -> int:
    from .mcp.server import main as serve_mcp

    return serve_mcp()


def _serve(args: argparse.Namespace) -> int:
    if args.port is not None and not 0 <= args.port <= 65535:
        say("--port takes a port number from 0 to 65535.")
        return BAD_REQUEST
    try:
        from .server import serve
    except ImportError:
        say("The page needs FastAPI and uvicorn, so install dome-copilot-local again with pip.")
        return BAD_REQUEST
    try:
        serve(open_browser=not args.no_browser, port=args.port, host=args.host, demo=args.demo)
    except ValueError as bad:
        say(str(bad))
        return BAD_REQUEST
    except OSError:
        say("The port is in use or cannot be used, so choose another with --port.")
        return BAD_REQUEST
    except KeyboardInterrupt:
        pass
    return DONE


def _validate(args: argparse.Namespace) -> int:
    from .core.fields import PATHS
    from .entry import Invalid, tally, validate

    evidence = _read_json(args.evidence) if args.evidence is not None else None
    if args.evidence is not None and evidence is None:
        return BAD_REQUEST
    try:
        document = json.loads(args.entry.read_text(encoding="utf-8"))
    except FileNotFoundError:
        say(f"{args.entry} was not found.")
        return BAD_REQUEST
    except (OSError, UnicodeDecodeError, ValueError):
        say(f"{args.entry} could not be read as JSON.")
        return BAD_REQUEST
    if not isinstance(document, dict):
        say(f"{args.entry} does not hold one JSON object, so it does not fit DOME schema v1.0.0.")
        return NOT_VALID
    try:
        validate(document)
    except Invalid as invalid:
        say(f"{args.entry} does not fit DOME schema v1.0.0:")
        for problem in invalid.problems:
            say(f"  {problem}")
        return NOT_VALID
    say(f"{args.entry} fits DOME schema v1.0.0.")
    if evidence is not None:
        answered, found = tally(document, evidence)
        quotes = "quote" if found == 1 else "quotes"
        say(f"{answered} of {len(PATHS)} fields answered, {found} {quotes} found in the paper.")
    return DONE


def _read_json(path: Path) -> dict[str, Any] | None:
    """One JSON object from a file. None after a message when it cannot be read."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        say(f"{path} was not found.")
        return None
    except (OSError, UnicodeDecodeError, ValueError):
        say(f"{path} could not be read as JSON.")
        return None
    if not isinstance(found, dict):
        say(f"{path} does not hold one JSON object.")
        return None
    return found


def _save_draft(args: argparse.Namespace) -> int:
    from . import registry
    from .entry import Invalid, validate

    document = _read_json(args.entry)
    if document is None:
        return BAD_REQUEST
    evidence = _read_json(args.evidence) if args.evidence is not None else {}
    if evidence is None:
        return BAD_REQUEST
    try:
        validate(document)
    except Invalid as invalid:
        say(f"{args.entry} does not fit DOME schema v1.0.0, so it was not saved:")
        for problem in invalid.problems:
            say(f"  {problem}")
        return NOT_VALID
    address = (args.registry or os.environ.get(envnames.REGISTRY_URL, "")).strip()
    if not address:
        say(f"Give the Registry address with --registry or {envnames.REGISTRY_URL}.")
        return BAD_REQUEST
    deposit = registry.is_deposit_token(os.environ.get(envnames.REGISTRY_TOKEN, ""))
    try:
        site = registry.registry_address(address)
        payload = (
            registry.deposit_payload(document, evidence)
            if deposit
            else registry.working_payload(document, evidence)
        )
    except registry.RegistryError as error:
        say(error.message)
        return BAD_REQUEST
    if args.dry_run:
        print(json.dumps({"registry": site, **payload}, indent=2, ensure_ascii=False))
        say("Nothing was sent, because this was a dry run.")
        return DONE
    token = os.environ.get(envnames.REGISTRY_TOKEN, "").strip()
    if not token:
        say(f"Set {envnames.REGISTRY_TOKEN} to a token from your account page on {site}.")
        return BAD_REQUEST
    try:
        with registry.client_for(site, token) as client:
            if args.entry_id is None and not args.allow_duplicate:
                others = _entries_for_paper(client, document)
                if others:
                    say("The Registry already has an entry for this paper, so nothing was saved:")
                    for other in others:
                        say(f"  {other['id']} {other['title']}")
                    say(
                        "Run again with --entry-id to fill your draft, or with --allow-duplicate "
                        "to make another."
                    )
                    return BAD_REQUEST
            result = client.save_entry(document, evidence, entry_id=args.entry_id)
    except (registry.BadAddress, registry.BadToken, registry.InvalidInput) as error:
        say(error.message)
        return BAD_REQUEST
    except registry.RegistryError as error:
        say(error.message)
        return REGISTRY_FAULT
    say(f"Saved {len(result.saved)} answers to the draft at {result.url}.")
    for refused in result.refused:
        say(f"  {refused['path']}: {refused['message']}")
    if result.blank:
        say(f"Left out {len(result.blank)} blank answers, so their earlier drafts stay.")
    for other in result.duplicates:
        say(f"The Registry has another entry for this paper: {other['id']} {other['title']}")
    if deposit:
        say("The entry is private. Check it on that page, and a curator publishes it.")
    else:
        say("Check and accept the answers on that page, then submit the entry there.")
    print(result.url)
    return DONE


def _entries_for_paper(client: Any, document: dict[str, Any]) -> list[dict[str, str]]:
    """The entries the Registry already has for the paper of the document, by its identifier."""
    from . import registry

    if not hasattr(client, "resolve"):
        # The current Registry cannot look up entries with a deposition token.
        return []
    publication = document.get("publication")
    publication = publication if isinstance(publication, dict) else {}
    for name in ("doi", "pmid", "pmcid"):
        identifier = publication.get(name)
        if not isinstance(identifier, str) or not identifier.strip():
            continue
        try:
            found = client.resolve(identifier)
        except (registry.NotFound, registry.Unprocessable):
            continue
        listed = found.get("duplicates") if isinstance(found, dict) else None
        return [
            {"id": str(d.get("id", "")), "title": str(d.get("title", ""))}
            for d in listed or []
            if isinstance(d, dict)
        ]
    return []


def _key(args: argparse.Namespace, provider: str | None = None) -> str | None:
    """The key from the environment, or the provider's own. None after a message when it cannot
    be found."""
    if args.key_env is None:
        if provider:
            from .providers.keys import KeyStore, KeyStoreError

            try:
                found = KeyStore().get(provider)
            except KeyStoreError:
                found = None
            if found is not None:
                return found.reveal()
        return os.environ.get(KEY_ENV, "")
    # The value is never shown, in case it is the key itself.
    if not ENV_NAME.fullmatch(args.key_env):
        say("--key-env takes the name of an environment variable, not the key itself.")
        return None
    key = os.environ.get(args.key_env, "")
    if not key:
        say(f"{args.key_env} is not set, so set it to your key or leave out --key-env.")
        return None
    return key


def _read_pdfs(paths: Sequence[Path]) -> list[bytes] | None:
    from .draft import MAX_FILE

    found = []
    for path in paths:
        try:
            with open(path, "rb") as handle:
                # One byte more than allowed is enough for draft() to refuse a file too large.
                found.append(handle.read(MAX_FILE + 1))
        except FileNotFoundError:
            say(f"{path} was not found.")
            return None
        except OSError:
            say(f"{path} could not be read.")
            return None
    return found


class Progress:
    """Keeps each event, saves it to the events file, and writes a short line to stderr."""

    def __init__(self, events_file: Any) -> None:
        self.events: list[dict[str, Any]] = []
        self._file = events_file
        self._done = -1

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        if self._file is not None:
            self._file.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._file.flush()
        line = self._line(event)
        if line:
            say(line)

    def _line(self, event: dict[str, Any]) -> str | None:
        kind = event.get("type")
        if kind == "stage":
            return str(event.get("message", ""))
        if kind == "started":
            pages = event.get("pages") or 0
            read = f", {pages} {'page' if pages == 1 else 'pages'} read" if pages else ""
            return f"Model {event.get('model')}{read}."
        if kind == "progress" and event.get("done") != self._done:
            self._done = event.get("done", 0)
            return f"{self._done} of {event.get('total')} done."
        if kind == "warning":
            return f"Warning: {event.get('message')}"
        if kind == "error":
            return f"{'Stopped' if event.get('fatal') else 'Note'}: {event.get('message')}"
        if kind == "done":
            return f"Finished with {event.get('answers')} answers."
        return None

    def fatal(self) -> dict[str, Any] | None:
        return next((e for e in self.events if e.get("type") == "error" and e.get("fatal")), None)

    def finished(self) -> bool:
        return any(e.get("type") == "done" for e in self.events)

    def unusable(self) -> bool:
        """True when no answer has a quote that was found in the paper."""
        return any(
            e.get("type") == "warning" and e.get("code") == "draft_unusable" for e in self.events
        )

    def cost(self) -> float | None:
        used = [e for e in self.events if e.get("type") == "usage"]
        value = used[-1].get("costUsd") if used else None
        return value if isinstance(value, int | float) else None


def _paper(args: argparse.Namespace) -> tuple[str | None, list[Path]] | None:
    """The identifier of the paper and the PDFs. None after a message."""
    from .sources.resolve import IDENTIFIER

    given = list(args.pdfs)
    identifier = args.paper_id.strip() if args.paper_id else None
    if identifier is not None and not IDENTIFIER.fullmatch(identifier):
        say("--id takes a DOI, a PMID or a PMCID, such as 10.1234/abc or PMC123456.")
        return None
    first = given[0].strip() if given else ""
    if first and not Path(first).exists() and IDENTIFIER.fullmatch(first):
        if identifier is not None:
            say("Give the identifier of the paper once, as the paper or with --id.")
            return None
        identifier = first
        given = given[1:]
    if identifier is None and not given:
        say("Give the PDF of the paper, or its DOI, PMID or PMCID.")
        return None
    return identifier, [Path(p) for p in given]


def _look_up(identifier: str) -> dict[str, str] | None:
    """The publication of the paper, or None after a warning. Never fatal."""
    from .sources.resolve import publication

    try:
        found = publication(identifier)
    except Exception:  # A failed lookup must not stop the run.
        found = None
    if found is None:
        say(
            "Warning: The details of the paper could not be looked up, so the entry has only "
            "what the paper itself shows."
        )
        return None
    title = " ".join(found.get("title", "").split())
    if title.isprintable() and title:
        say(f"Found the paper: {title[:300]}")
    return found


def _printed_id(events: list[dict[str, Any]]) -> str | None:
    """A DOI, PMCID or PMID that the run found on the first pages of the paper."""
    printed = {
        e.get("field"): e.get("value")
        for e in events
        if e.get("type") == "publication" and isinstance(e.get("value"), str)
    }
    return next((printed[k] for k in ("doi", "pmcid", "pmid") if printed.get(k)), None)


def _run(args: argparse.Namespace) -> int:
    from .draft import BadRequest, model
    from .providers import address

    paper = _paper(args)
    if paper is None:
        return BAD_REQUEST
    identifier, pdf_paths = paper
    for path in (args.out, args.evidence, args.events):
        if path is not None and not path.parent.is_dir():
            say(f"The folder for {path} does not exist, so create it or choose another.")
            return BAD_REQUEST
    if not args.provider and not args.base_url:
        say("Choose the model service with --provider or --base-url.")
        return BAD_REQUEST
    key = _key(args, args.provider)
    if key is None:
        return BAD_REQUEST
    try:
        chosen = model(
            args.base_url or "",
            args.model,
            key,
            thinking=args.thinking,
            provider=args.provider,
            cap=args.context_limit,
        )
    except BadRequest as bad:
        say(bad.message)
        return BAD_REQUEST
    pdfs = _read_pdfs(pdf_paths)
    if pdfs is None:
        return BAD_REQUEST
    known: dict[str, str] | None = None
    if identifier is not None and (not args.no_publication or not pdfs):
        known = _look_up(identifier)
    text = None
    if not pdfs:
        text = _open_text(identifier, known)
        if text is None:
            return BAD_REQUEST
    events_file = None
    if args.events is not None:
        try:
            events_file = open(args.events, "w", encoding="utf-8")  # noqa: SIM115
        except OSError:
            say(f"{args.events} could not be written.")
            return BAD_REQUEST
    try:
        progress = Progress(events_file)
        code = _draft(args, chosen, pdfs, progress, text=text, known=known)
    except (KeyboardInterrupt, asyncio.CancelledError):
        say("Cancelled, and nothing was saved.")
        return CANCELLED
    finally:
        if events_file is not None:
            events_file.close()
    if code is not None:
        return code
    if args.no_publication:
        known = None
    elif identifier is None and (printed := _printed_id(progress.events)):
        known = _look_up(printed)
    code = _write(args, progress, address.check(chosen.provider.base_url).host, known)
    if code == DONE and progress.unusable():
        say(
            "No answer has a quote that was found in the paper, so check the saved files and try "
            "a larger model."
        )
        return DRAFT_UNUSABLE
    return code


def _open_text(identifier: str | None, known: dict[str, str] | None) -> str | None:
    """The open full text of a paper given by its identifier. None after a message."""
    from .sources import fulltext

    if known is None:
        say("No paper was found for this identifier, so check it or add the PDF.")
        return None
    try:
        text, _ = fulltext.open_text(known.get("pmcid", ""), known.get("doi", ""))
    except Exception:  # Any fault of the service means no text.
        text = None
    if not text:
        say(f"No open full text was found for {identifier}, so add the PDF of the paper.")
        return None
    return text


def _draft(
    args: argparse.Namespace,
    chosen: Any,
    pdfs: list[bytes],
    progress: Progress,
    *,
    text: str | None = None,
    known: dict[str, str] | None = None,
) -> int | None:
    """Runs the draft. The exit code when it did not finish, None when it did.

    Without a looked-up paper, the large model mode reads the title, authors and identifiers from
    the first pages, and a looked-up one is compared with the PDF.
    """
    from . import draft as library

    publication = known is None and not args.no_publication
    title = known.get("title") or None if known else None
    try:
        asyncio.run(
            library.draft(
                chosen,
                progress,
                pdfs=pdfs,
                text=text,
                title=title if text is not None else None,
                mode=args.mode,
                publication=publication,
                known=known if pdfs and known else None,
                max_cost_usd=args.max_cost_usd,
            )
        )
    except library.BadRequest as bad:
        say(bad.message)
        return BAD_REQUEST
    fatal = progress.fatal()
    if fatal is not None:
        code = fatal.get("code")
        if code == "not_ml":
            return NOT_ML
        return BAD_REQUEST if code in INPUT_CODES else MODEL_FAULT
    if not progress.finished():
        say("The run ended before it finished, please try again.")
        return MODEL_FAULT
    return None


def _write(
    args: argparse.Namespace,
    progress: Progress,
    host: str,
    known: dict[str, str] | None = None,
) -> int:
    from .entry import PUBLICATION_FIELDS, Invalid, build

    found = {k: v for k, v in (known or {}).items() if k in PUBLICATION_FIELDS}
    try:
        made = build(progress.events, publication=found, host=host)
    except Invalid:
        say("The draft does not fit DOME schema v1.0.0, so it was not saved.")
        return MODEL_FAULT
    for path, document in ((args.out, made.entry), (args.evidence, made.evidence)):
        if path is None:
            continue
        try:
            path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8")
        except OSError:
            say(f"{path} could not be written.")
            return BAD_REQUEST
        say(f"Saved {path}.")
    cost = progress.cost()
    if cost is not None:
        say(f"The run cost about {cost:.4f} US dollars.")
    return DONE


def _providers_list(args: argparse.Namespace) -> int:
    from .providers.catalog import load

    keys = {"required": "key needed", "optional": "key optional", "none": "no key"}
    for entry in load().entries:
        if args.local and not entry.local:
            continue
        where = entry.base_url or "an address you type"
        print(f"{entry.id:<12} {entry.label:<36} {keys[entry.key]:<13} {where}")
    return DONE


def _provider_and_key(args: argparse.Namespace) -> tuple[Any, str] | None:
    """The catalogue entry and the key. None after a message."""
    from .providers.catalog import load

    try:
        entry = load().get(args.provider)
    except KeyError:
        say(f"No provider has the id {args.provider[:64]!r}, see `dome-copilot providers list`.")
        return None
    key = _key(args, entry.id)
    return (entry, key) if key is not None else None


def _providers_models(args: argparse.Namespace) -> int:
    from .core.errors import RunError
    from .providers import Refused, address, models, new_http_client

    found = _provider_and_key(args)
    if found is None:
        return BAD_REQUEST
    entry, key = found
    try:
        base = entry.address(args.base_url or "")
    except Refused as refused:
        say(refused.message)
        return BAD_REQUEST

    async def ask() -> Any:
        async with new_http_client(models.LIST_SECONDS) as http:
            return await models.list_models(
                http,
                entry.list_models,
                base,
                key,
                adapter=entry.adapter,
                local=address.check(base).local,
            )

    try:
        listed = asyncio.run(ask())
    except RunError as error:
        say(error.message)
        return MODEL_FAULT
    for info in listed.models:
        context = f"  {info.context_tokens:,} tokens" if info.context_tokens else ""
        print(f"{info.id}{context}")
    if not listed.models:
        say("The provider listed no models, so type the model name.")
    return DONE


def _providers_test(args: argparse.Namespace) -> int:
    from .draft import BadRequest, model
    from .providers import address, new_http_client, probe

    found = _provider_and_key(args)
    if found is None:
        return BAD_REQUEST
    entry, key = found
    try:
        chosen = model(args.base_url or "", args.model, key, provider=entry.id)
    except BadRequest as bad:
        say(bad.message)
        return BAD_REQUEST
    local = address.check(chosen.provider.base_url).local

    async def ask() -> Any:
        async with new_http_client() as http:
            return await probe.probe(
                http,
                chosen.provider,
                chosen.key,
                chosen.name,
                list_kind=entry.list_models,
                local=local,
            )

    result = asyncio.run(ask())
    say(result.message)
    if result.context_tokens:
        say(f"The model takes about {result.context_tokens:,} tokens at once.")
    return DONE if result.ok else MODEL_FAULT
