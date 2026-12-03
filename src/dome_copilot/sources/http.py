"""One small GET for the public services that give a paper's details and its open text.

No key goes to any of them. A redirect is followed, because these services move their pages, and
an answer larger than `limit` is cut off with TooLarge.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from .. import __version__

CONTACT_EMAIL = "contact@dome-ml.org"
USER_AGENT = f"dome-copilot-local/{__version__} (mailto:{CONTACT_EMAIL})"
MAX_BYTES = 100 * 1024 * 1024


class TooLarge(Exception):
    """The answer was larger than the limit, so it was not read to the end."""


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
FAULTS = (httpx.HTTPError, TooLarge, ValueError, RecursionError)


def get(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,
    limit: int = MAX_BYTES,
) -> Fetched:
    """The status and body of a GET. Raises one of FAULTS when it cannot be read."""
    with (
        httpx.Client(
            follow_redirects=True, timeout=timeout, headers={"User-Agent": USER_AGENT}
        ) as client,
        client.stream("GET", url, params=params) as response,
    ):
        body = bytearray()
        for chunk in response.iter_bytes(65_536):
            body += chunk
            if len(body) > limit:
                raise TooLarge
        return Fetched(response.status_code, bytes(body))
