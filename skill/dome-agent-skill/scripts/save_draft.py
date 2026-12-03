#!/usr/bin/env python3
"""Saves a checked DOME answers file to DOME Registry v3 as a draft.

The draft belongs to the owner of the token. A person then opens it on the website, checks and
accepts each answer, and submits it for review there. This script never submits: a Registry
token can create and fill its owner's drafts and nothing else.

It needs two settings in the environment, the same names the dome-copilot app reads:
    DOME_COPILOT_REGISTRY_URL    the address of the Registry website, such as https://registry.dome-ml.org
    DOME_COPILOT_REGISTRY_TOKEN  a personal token (drs_...) from the account page of the Registry
The older names DOME_REGISTRY_URL and DOME_REGISTRY_TOKEN still work when the new ones are not set.

Steps, each one request:
    1. POST  /api/resolve                 finds the paper and other entries for it
    2. POST  /api/entries                 creates the draft
    3. GET   /api/entries/<id>/working     reads the draft and its rev
    4. PATCH /api/entries/<id>/working     saves the answers with source agent_skill, quote and page

With --entry-id it fills an existing draft and starts at step 3. An answer that a person wrote or
accepted is left as it is. With --dry-run it prints the exact requests and sends nothing.

Usage:
    python3 save_draft.py dome-answers.json --dry-run
    python3 save_draft.py dome-answers.json
    python3 save_draft.py dome-answers.json --entry-id <id>

Prints one JSON object on stdout. Exit code 0 when saved (or for a dry run), 1 when the Registry
refused, 2 for a problem with the input or settings, 3 when the paper already has entries and
--allow-duplicate was not given.
"""

import argparse
import ipaddress
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dome_common import PATHS, emit, is_null, load_json  # noqa: E402
from validate_entry import validate  # noqa: E402

SOURCE = "agent_skill"
DRAFTED = ("copilot", "agent_skill")
USER_AGENT = "dome-agent-skill/0.2 (save_draft.py)"
CHANGE_NOTE = "Answers drafted with the DOME agent skill, for the owner to check."
REDACTED = "Bearer drs_<redacted>"
# The first name that is set wins. The app's names come first, and the skill's older names after.
URL_NAMES = ("DOME_COPILOT_REGISTRY_URL", "DOME_REGISTRY_URL")
TOKEN_NAMES = ("DOME_COPILOT_REGISTRY_TOKEN", "DOME_REGISTRY_TOKEN")
URL_NAME, TOKEN_NAME = URL_NAMES[0], TOKEN_NAMES[0]


def setting(names: tuple[str, ...]) -> str:
    """The value of the first of these environment variables that is set."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


class SettingsError(Exception):
    pass


class RegistryError(Exception):
    def __init__(self, status: int, message: str, body: object = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


def site_url(raw: str) -> str:
    """The website address, checked. https for any host, http only on this machine or a private network."""
    url = raw.strip().rstrip("/")
    if url.endswith("/api"):
        url = url[: -len("/api")]
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise SettingsError(f"{URL_NAME} must be a web address such as https://registry.dome-ml.org, not {raw!r}.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise SettingsError(f"{URL_NAME} must not hold a user name, password, query or fragment.")
    if _link_local(parts.hostname):
        raise SettingsError(f"{URL_NAME} cannot be a link-local address such as 169.254.169.254.")
    if parts.scheme == "http" and not _local(parts.hostname):
        raise SettingsError("Use https for a Registry on another machine, so the token is not sent in clear text.")
    return url


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _link_local(host: str) -> bool:
    address = _ip(host)
    return address is not None and address.is_link_local


def _local(host: str) -> bool:
    """This machine or a private network. Link-local addresses, which is_private includes, are not."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    address = _ip(host)
    if address is None or address.is_link_local:
        return False
    return address.is_loopback or address.is_private


def identifier_of(data: dict) -> str:
    publication = data.get("publication") or {}
    for key in ("doi", "pmcid", "pmid"):
        value = str(publication.get(key) or "").strip()
        if value:
            return value
    return str(data.get("identifier") or "").strip()


def publication_of(data: dict) -> dict:
    """What the Registry accepts when it cannot find the paper itself."""
    publication = data.get("publication") or {}
    out = {key: str(publication.get(key) or "") for key in ("title", "authors", "year", "doi", "pmid", "pmcid")}
    out = {k: v for k, v in out.items() if v}
    tags = tags_of(data)
    if tags:
        out["tags"] = tags
    return out


def tags_of(data: dict) -> list[str]:
    publication = data.get("publication") or {}
    tags = publication.get("tags", data.get("tags", [])) or []
    return [t for t in tags if isinstance(t, str) and t.strip()]


def answer_inputs(data: dict) -> list[dict]:
    """The answers as PATCH /api/entries/<id>/working takes them."""
    out = []
    answers = data.get("answers") or {}
    for path in PATHS:
        answer = answers.get(path)
        if not isinstance(answer, dict):
            continue
        value = str(answer.get("value") or "").strip()
        if not value:
            continue
        item: dict = {"path": path, "value": value, "source": SOURCE}
        if not is_null(value):
            if isinstance(answer.get("quote"), str) and answer["quote"].strip():
                item["quote"] = answer["quote"].strip()
            if isinstance(answer.get("page"), int) and answer["page"] >= 1:
                item["page"] = answer["page"]
        out.append(item)
    return out


def detail_inputs(data: dict) -> list[dict]:
    """Optional typed details, sent only when the answers file has them."""
    out = []
    for detail in data.get("details") or []:
        if not isinstance(detail, dict) or not detail.get("path") or not detail.get("key"):
            continue
        item = {"path": detail["path"], "key": detail["key"], "value": detail.get("value"), "source": SOURCE}
        if isinstance(detail.get("quote"), str) and detail["quote"].strip():
            item["quote"] = detail["quote"].strip()
        if isinstance(detail.get("page"), int) and detail["page"] >= 1:
            item["page"] = detail["page"]
        out.append(item)
    return out


def written_by_person(working: dict, path: str) -> bool:
    """True when the draft holds a value that a person wrote, edited or accepted. The token may not change it."""
    section, field = path.split("/")
    value = ((working.get("content") or {}).get(section) or {}).get(field)
    if not isinstance(value, str) or not value.strip():
        return False
    origin = (working.get("provenance") or {}).get(path) or {}
    untouched = origin.get("source") in DRAFTED and not origin.get("accepted") and not origin.get("edited")
    return not untouched


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token must not follow a redirect to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


class Registry:
    def __init__(self, site: str, token: str, timeout: float = 30) -> None:
        self.site = site
        self.api = site + "/api"
        self.token = token
        self.timeout = timeout

    def call(self, method: str, path: str, body: object = None) -> object:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.api + path, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Accept", "application/json")
        request.add_header("User-Agent", USER_AGENT)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise _refusal(exc) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RegistryError(0, f"The Registry at {self.site} could not be reached ({reason}), so check {URL_NAME} and your connection.") from None
        return json.loads(raw) if raw.strip() else None


def _refusal(exc: urllib.error.HTTPError) -> RegistryError:
    try:
        body = json.loads(exc.read() or b"null")
    except ValueError:
        body = None
    said = body.get("message") if isinstance(body, dict) else None
    said = " ".join(said) if isinstance(said, list) else said
    status = exc.code
    if status == 401:
        message = f"The Registry did not accept the token, so make a new one on your account page and set {TOKEN_NAME} again."
    elif status == 403:
        message = "A token can only create and fill your own drafts, so do this on the website instead."
    elif status == 409:
        message = "Someone saved this entry after the script read it, so open it on the website, check the answers and run the script again."
    elif status == 429:
        wait = exc.headers.get("Retry-After") if exc.headers else None
        message = f"The Registry has had too many requests, so wait {wait + ' seconds' if wait else 'a minute'} and run the script again."
    elif status == 404:
        message = "The Registry found no such entry for this token, so check the entry id."
    elif status == 422:
        message = "The Registry could not save this, so read the problems below and fix the answers file."
    elif 300 <= status < 400:
        where = exc.headers.get("Location", "another address") if exc.headers else "another address"
        message = f"The Registry sent the request on to {where}, so set {URL_NAME} to the Registry's own https address."
    else:
        message = f"The Registry answered with HTTP {status}."
    if said and status not in (401, 429):
        message += f" The Registry said: {said}"
    return RegistryError(status, message, body)


def dry_run(site: str, data: dict, entry_id: str | None, change_note: str) -> dict:
    api = (site or f"<{URL_NAME}>") + "/api"
    headers = {"Authorization": REDACTED, "Content-Type": "application/json", "Accept": "application/json"}
    identifier = identifier_of(data)
    requests: list[dict] = []
    if not entry_id:
        if identifier:
            requests.append({"step": "resolve", "method": "POST", "url": f"{api}/resolve",
                             "headers": headers, "body": {"identifier": identifier}})
            create = {"identifier": identifier}
            if tags_of(data):
                create["publication"] = {"tags": tags_of(data)}
        else:
            create = {"publication": publication_of(data)}
        requests.append({"step": "create", "method": "POST", "url": f"{api}/entries", "headers": headers,
                         "body": create,
                         "note": "If the Registry finds no paper for the identifier, the script sends the publication instead."})
    target = entry_id or "<id from the create step>"
    requests.append({"step": "read", "method": "GET", "url": f"{api}/entries/{target}/working",
                     "headers": {k: v for k, v in headers.items() if k != "Content-Type"}})
    patch: dict = {"rev": "<rev from the read step>", "answers": answer_inputs(data), "changeNote": change_note}
    details = detail_inputs(data)
    if details:
        patch["details"] = details
    requests.append({"step": "save", "method": "PATCH", "url": f"{api}/entries/{target}/working",
                     "headers": headers, "body": patch,
                     "note": "Answers a person already wrote or accepted are left out before sending."})
    return {
        "ok": True,
        "dry_run": True,
        "sent": False,
        "requests": requests,
        "submits": False,
        "next": "Nothing was sent. Run again without --dry-run to save the draft, after the person says yes.",
    }


def save(registry: Registry, data: dict, entry_id: str | None, change_note: str, allow_duplicate: bool) -> dict:
    steps: list[str] = []
    existing = bool(entry_id)
    if not entry_id:
        identifier = identifier_of(data)
        create: dict
        if identifier:
            try:
                resolved = registry.call("POST", "/resolve", {"identifier": identifier}) or {}
                steps.append("resolve")
                duplicates = resolved.get("duplicates") or []
                if duplicates and not allow_duplicate:
                    return {
                        "ok": False,
                        "duplicates": duplicates,
                        "message": "The Registry already has an entry for this paper, so ask the person whether to add another. "
                                   "Run again with --allow-duplicate to go ahead, or with --entry-id to fill one of their drafts.",
                    }
                create = {"identifier": identifier}
                if tags_of(data):
                    create["publication"] = {"tags": tags_of(data)}
            except RegistryError as exc:
                if exc.status not in (404, 422):
                    raise
                steps.append("resolve (no paper found, sending the publication)")
                create = {"publication": publication_of(data)}
        else:
            create = {"publication": publication_of(data)}
        try:
            created = registry.call("POST", "/entries", create) or {}
        except RegistryError as exc:
            if exc.status != 422 or "identifier" not in create:
                raise
            created = registry.call("POST", "/entries", {"publication": publication_of(data)}) or {}
        steps.append("create")
        entry_id = str(created.get("id") or "")
        if not entry_id:
            raise RegistryError(0, "The Registry made the entry but sent back no id, so look for it under My entries.")

    working = registry.call("GET", f"/entries/{urllib.parse.quote(entry_id, safe='')}/working") or {}
    steps.append("read")
    rev = working.get("rev")
    if not isinstance(rev, int):
        raise RegistryError(0, "The Registry sent a draft with no rev, so open it on the website.")

    answers, kept = [], []
    for item in answer_inputs(data):
        (kept if written_by_person(working, item["path"]) else answers).append(item)
    patch: dict = {"rev": rev, "answers": answers, "changeNote": change_note}
    details = detail_inputs(data)
    if details:
        patch["details"] = details
    if existing and tags_of(data) and not (working.get("publication") or {}).get("tags"):
        patch["publication"] = {"tags": tags_of(data)}
    saved = registry.call("PATCH", f"/entries/{urllib.parse.quote(entry_id, safe='')}/working", patch) or {}
    steps.append("save")

    link = f"{registry.site}/submit/{urllib.parse.quote(entry_id, safe='')}"
    return {
        "ok": True,
        "entry_id": entry_id,
        "rev": saved.get("rev"),
        "steps": steps,
        "saved": [a["path"] for a in answers],
        "kept_person_answers": [a["path"] for a in kept],
        "details": len(details),
        "submits": False,
        "link": link,
        "next": f"Open {link}, check and accept each answer, then send it for review on the website.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Save a checked DOME answers file to DOME Registry v3 as a draft. Never submits.")
    parser.add_argument("answers", help="The answers file, such as dome-answers.json")
    parser.add_argument("--dry-run", action="store_true", help="Print the exact requests and send nothing")
    parser.add_argument("--entry-id", help="Fill this existing draft instead of creating one")
    parser.add_argument("--allow-duplicate", action="store_true", help="Create a draft even when the paper already has an entry")
    parser.add_argument("--change-note", default=CHANGE_NOTE, help="The note saved with this change")
    parser.add_argument("--url", help=f"The Registry website address. Default: {URL_NAME}, or DOME_REGISTRY_URL")
    parser.add_argument("--timeout", type=float, default=30, help="Seconds to wait for each request")
    args = parser.parse_args(argv)

    try:
        data = load_json(args.answers)
    except Exception as exc:  # noqa: BLE001
        emit({"ok": False, "error": str(exc)})
        return 2
    report, _ = validate(data)
    if not report["valid"]:
        emit({"ok": False, "error": "The answers file is not valid, so run validate_entry.py and fix it first.",
              "problems": report["problems"]})
        return 2
    if report.get("kind") != "answers":
        emit({"ok": False, "error": "save_draft.py needs the answers file with quotes, not a plain entry."})
        return 2

    raw_url = args.url or setting(URL_NAMES)
    try:
        site = site_url(raw_url) if raw_url else ""
    except SettingsError as exc:
        emit({"ok": False, "error": str(exc)})
        return 2

    if args.dry_run:
        emit(dry_run(site, data, args.entry_id, args.change_note))
        return 0

    token = setting(TOKEN_NAMES)
    if not site:
        emit({"ok": False, "error": f"{URL_NAME} is not set, so set it to the address of the Registry website."})
        return 2
    if not token.startswith("drs_"):
        emit({"ok": False, "error": f"{TOKEN_NAME} is not set to a Registry token (drs_...), "
                                    "so make one on your account page and set it in your shell."})
        return 2

    try:
        result = save(Registry(site, token, args.timeout), data, args.entry_id, args.change_note, args.allow_duplicate)
    except RegistryError as exc:
        out = {"ok": False, "status": exc.status, "error": str(exc)}
        if isinstance(exc.body, dict):
            for key in ("problems", "current"):
                if key in exc.body:
                    out[key] = exc.body[key]
        emit(out)
        return 1
    emit(result)
    if result.get("duplicates"):
        return 3
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
