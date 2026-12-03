"""The errors of the Registry client. Each message is one sentence to show to the person as it is.

No message holds the token, a key or text from the paper.
"""

from collections.abc import Mapping, Sequence
from typing import Any


class RegistryError(Exception):
    """Anything that stopped a call to the Registry. `status` is the HTTP status, or None."""

    status: int | None = None
    # The draft that was made before the fault, so that a retry fills it instead of making
    # another. None when no draft was made.
    entry_id: str | None = None

    def __init__(self, message: str, *, server_message: str = "") -> None:
        super().__init__(message)
        self.message = message
        # What the Registry said, for a log or a details line. It is already a plain sentence.
        self.server_message = server_message


class BadAddress(RegistryError):
    """The Registry address cannot be used, so nothing was sent."""


class BadToken(RegistryError):
    """The token is not in the form of a Registry token, so nothing was sent."""


class InvalidInput(RegistryError, ValueError):
    """Something breaks a limit of the Registry, so nothing was sent. `paths` names the answers."""

    def __init__(self, message: str, paths: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.paths = list(paths)


class TokenRefused(RegistryError):
    """401: the token is wrong, expired, removed, or its account is suspended."""

    status = 401


class NotAllowed(RegistryError):
    """403: a token tried something other than reading and editing its owner's drafts."""

    status = 403


class NotFound(RegistryError):
    """404, or 410 for an entry that was removed for good."""

    status = 404


class Conflict(RegistryError):
    """409: someone saved first. `current` holds the rev on the Registry, when it was sent."""

    status = 409

    def __init__(
        self, message: str, *, server_message: str = "", current: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(message, server_message=server_message)
        self.current = dict(current or {})

    @property
    def current_rev(self) -> int | None:
        rev = self.current.get("rev")
        return rev if isinstance(rev, int) else None


class Unprocessable(RegistryError):
    """422, or 400: the Registry refused what was sent. `problems` lists `{path, message}`."""

    status = 422

    def __init__(
        self,
        message: str,
        *,
        server_message: str = "",
        problems: Sequence[Mapping[str, Any]] = (),
        status: int = 422,
    ) -> None:
        super().__init__(message, server_message=server_message)
        self.status = status
        self.problems = [
            {"path": str(p.get("path", "")), "message": str(p.get("message", ""))}
            for p in problems
            if isinstance(p, Mapping)
        ]

    def with_problems(self) -> str:
        """The message and then what the Registry said about each path, word for word."""
        said = [f"{p['path']}: {p['message']}" for p in self.problems if p["message"].strip()]
        return " ".join([self.message, *said])


class RateLimited(RegistryError):
    """429: too many requests. `retry_after` is in seconds, when the Registry said."""

    status = 429

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(RegistryError):
    """The Registry did not answer: no network, a wrong address, or it timed out."""


class ServerFault(RegistryError):
    """5xx, or an answer that is not the JSON the Registry sends."""
