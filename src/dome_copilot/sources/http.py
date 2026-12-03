"""One small GET for the public services that give a paper's details and its open text.

No key goes to any of them. A redirect is followed, because these services move their pages. An
answer larger than `limit` is cut off with TooLarge, and one that takes longer than `deadline` in
all is cut off with TooSlow, as `timeout` only bounds each read.

With `hosts`, the address and every redirect must be https on one of those hosts, or the GET is
refused with NotAllowed before anything is asked of that address.
"""

import json
import time
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

import httpx

from .. import __version__

CONTACT_EMAIL = "contact@dome-ml.org"
USER_AGENT = f"dome-copilot-local/{__version__} (mailto:{CONTACT_EMAIL})"
MAX_BYTES = 25 * 1024 * 1024
# The whole download, from the first byte asked for to the last one read.
DEADLINE_SECONDS = 120.0
# The clock, as a name of its own so that a test can move it.
_clock = time.monotonic


class TooLarge(Exception):
    """The answer was larger than the limit, so it was not read to the end."""


class TooSlow(Exception):
    """The answer took longer than the deadline, so it was not read to the end."""


class NotAllowed(ValueError):
    """The address, or a redirect, is not https on one of the hosts allowed for this GET."""


# Redirects followed when `hosts` is given. The services that send them need one or two.
MAX_REDIRECTS = 5


@dataclass(frozen=True)
class Fetched:
    status: int
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.content)


# What a failed fetch raises. Each caller turns them into None and a line in the log.
FAULTS = (httpx.HTTPError, TooLarge, TooSlow, ValueError, RecursionError)


def get(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,
    limit: int = MAX_BYTES,
    deadline: float = DEADLINE_SECONDS,
    hosts: Collection[str] | None = None,
) -> Fetched:
    """The status and body of a GET. Raises one of FAULTS when it cannot be read."""
    ends = _clock() + deadline
    with httpx.Client(
        follow_redirects=hosts is None, timeout=timeout, headers={"User-Agent": USER_AGENT}
    ) as client:
        # Merged with any query in the address, as the client would merge them.
        address = httpx.URL(url).copy_merge_params(params or {})
        for _ in range(MAX_REDIRECTS + 1):
            if _clock() > ends:
                raise TooSlow
            if hosts is not None:
                _check(address, hosts)
            with client.stream("GET", address) as response:
                if hosts is not None and response.is_redirect:
                    address = response.url.join(response.headers.get("location", ""))
                    continue
                body = bytearray()
                # Each piece as it comes, so that a slow trickle meets the deadline check.
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > limit:
                        raise TooLarge
                    if _clock() > ends:
                        raise TooSlow
                return Fetched(response.status_code, bytes(body))
        raise NotAllowed("too many redirects")


def _check(address: httpx.URL, hosts: Collection[str]) -> None:
    if address.scheme != "https" or address.host not in hosts or address.port not in (None, 443):
        raise NotAllowed("not an allowed address")
