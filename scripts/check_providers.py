#!/usr/bin/env python3
"""Checks that the address of each provider in the catalogue still answers. Sends no key.

One GET to each base URL that is not on the person's own computer. Any HTTP reply counts as alive,
even 401 or 404, because the address answered. A failed name lookup, a refused or reset connection,
a certificate fault or a timeout counts as a problem. Each address is tried twice before it counts.

    python3 scripts/check_providers.py --report report.md

Exit 0 when every address answered, 1 when some did not, 2 when the catalogue cannot be read.
The report is Markdown, for the issue that the weekly workflow opens or updates.
"""

import argparse
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CATALOGUE = Path(__file__).resolve().parent.parent / "src/dome_copilot/providers/providers.yml"
USER_AGENT = "dome-copilot-local providers check"
TIMEOUT = 20
TRIES = 2
PAUSE = 5


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    base_url: str


@dataclass(frozen=True)
class Result:
    provider: Provider
    alive: bool
    detail: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is a reply, so it is not followed."""

    def redirect_request(self, *_: Any) -> None:
        return None


def _entries(found: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(found, Mapping) and "providers" in found:
        found = found["providers"]
    if isinstance(found, Mapping):
        return [{"id": key, **value} for key, value in found.items() if isinstance(value, Mapping)]
    if isinstance(found, list):
        return [item for item in found if isinstance(item, Mapping)]
    raise ValueError("The catalogue is not a list of providers.")


def providers(text: str) -> list[Provider]:
    """The providers to check: not local, and with a fixed https address."""
    out = []
    for item in _entries(yaml.safe_load(text)):
        address = str(item.get("base_url") or item.get("baseUrl") or "").strip()
        if item.get("local") is True or not address.startswith("https://") or "{" in address:
            continue
        name = str(item.get("id") or address)
        out.append(Provider(name, str(item.get("label") or name), address))
    return out


def probe(address: str, timeout: float = TIMEOUT) -> tuple[bool, str]:
    """(alive, what happened). Never sends a key or a body."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(address, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        with opener.open(request, timeout=timeout) as reply:
            return True, f"HTTP {reply.status}"
    except urllib.error.HTTPError as error:
        error.close()
        return True, f"HTTP {error.code}"
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, ssl.SSLError):
            return False, "certificate or TLS fault"
        if isinstance(reason, TimeoutError):
            return False, "no answer in time"
        return False, f"no connection ({type(reason).__name__})"
    except TimeoutError:
        return False, "no answer in time"
    except (ConnectionError, ssl.SSLError, OSError) as error:
        return False, f"no connection ({type(error).__name__})"


def check(
    found: list[Provider],
    send: Callable[[str], tuple[bool, str]] | None = None,
    tries: int = TRIES,
    pause: float | None = None,
) -> list[Result]:
    send = send or probe
    pause = PAUSE if pause is None else pause
    results = []
    for provider in found:
        alive, detail = False, ""
        for attempt in range(tries):
            if attempt:
                time.sleep(pause)
            alive, detail = send(provider.base_url)
            if alive:
                break
        results.append(Result(provider, alive, detail))
    return results


def report(results: list[Result], when: str) -> str:
    failed = [r for r in results if not r.alive]
    lines = [
        f"The weekly check on {when} found {len(failed)} of {len(results)} provider addresses "
        "not answering. No key was sent and no model was called.",
        "",
        "| Provider | Address | What happened |",
        "|---|---|---|",
    ]
    lines += [f"| {r.provider.label} | {r.provider.base_url} | {r.detail} |" for r in failed]
    lines += [
        "",
        "Check the provider's documents for a new address, then update `providers.yml` with the "
        "`providers-refresh` skill. Close this issue when the addresses answer again.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--catalogue", type=Path, default=CATALOGUE)
    parser.add_argument("--report", type=Path, help="Where to write the Markdown report.")
    parser.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    arguments = parser.parse_args(argv)
    try:
        found = providers(arguments.catalogue.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as error:
        message = f"The catalogue could not be read: {type(error).__name__}.\n"
        if arguments.report:
            arguments.report.write_text(message, encoding="utf-8")
        print(message, end="", file=sys.stderr)
        return 2
    results = check(found)
    for result in results:
        mark = "ok  " if result.alive else "FAIL"
        print(f"{mark} {result.provider.id}: {result.detail}")
    if all(r.alive for r in results):
        return 0
    if arguments.report:
        arguments.report.write_text(report(results, arguments.date), encoding="utf-8")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
