"""Which model addresses the app may call. It replaces the stricter rule of DOME Registry v3.

https may go to any host on any port. Plain http may go only to this computer and private
networks, so a key or a paper never crosses the internet unencrypted. Names are not looked up:
a name counts as local only by its form, such as localhost, host.docker.internal or a single word
like a Docker service name. A host written as numbers, such as 3627734734, 0x08080808 or 127.1, is
an IPv4 address to the system that connects, so it is read as one and the address rules apply.
"""

import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_ADDRESS = 300
SUFFIXES = ("/chat/completions", "/messages")
# Shared address space, used by Tailscale and some home routers. Python does not count it private.
SHARED = ipaddress.ip_network("100.64.0.0/10")
LOCAL_NAMES = frozenset(
    [
        "localhost",
        "host.docker.internal",
        "gateway.docker.internal",
        "host.containers.internal",
    ]
)
# Endings that the public name system never gives out.
LOCAL_ENDINGS = (".localhost", ".local", ".internal", ".lan", ".home.arpa")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PATH = re.compile(r"(?:/[A-Za-z0-9._~@:+-]+)*")
# Characters of an IPv4 address written as decimal, octal or hex numbers.
_NUMBERS = re.compile(r"[0-9a-fx.]+")


class Refused(ValueError):
    """The address must not be used. The message is a sentence to show as it is."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Address:
    scheme: str
    host: str
    port: int | None
    path: str
    local: bool

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        port = f":{self.port}" if self.port is not None else ""
        return f"{self.scheme}://{host}{port}{self.path}"


def _numeric(host: str) -> bool:
    """True when the system would read the host as an IPv4 address, not look it up as a name."""
    last = host.rsplit(".", 1)[-1]
    return last.isdigit() or last.startswith("0x")


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if not _numeric(host) or not _NUMBERS.fullmatch(host):
            return None
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_name(host: str) -> bool:
    labels = host.split(".")
    return len(host) <= 253 and all(_LABEL.fullmatch(label) for label in labels)


def is_local(host: str) -> bool:
    """True for this computer and private networks, by the form of the host alone."""
    ip = _ip(host)
    if ip is not None:
        if ip.is_link_local:
            return False
        return ip.is_loopback or ip.is_private or (ip.version == 4 and ip in SHARED)
    if _numeric(host):
        # Numbers that do not make an address are never trusted as a local name.
        return False
    return host in LOCAL_NAMES or host.endswith(LOCAL_ENDINGS) or "." not in host


def check(text: str) -> Address:
    """The address in one form, without a final slash. Raises Refused with a plain reason."""
    if not text or len(text) > MAX_ADDRESS or not text.isascii() or not text.isprintable():
        raise Refused("This address cannot be used, so check that it is typed correctly.")
    text = text.strip().rstrip("/")
    for suffix in SUFFIXES:
        if text.endswith(suffix):
            text = text.removesuffix(suffix).rstrip("/")
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise Refused("This address cannot be used, so check that it is typed correctly.") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise Refused(
            "The address must start with https://, or http:// for a model on your own computer."
        )
    if parts.username is not None or parts.password is not None:
        raise Refused("Put the key in the key field, not in the address.")
    if parts.query or parts.fragment or "?" in text or "#" in text:
        raise Refused("The address cannot have a ? or # part, so remove it.")
    host = (parts.hostname or "").lower()
    ip = _ip(host)
    if not host or (ip is None and (_numeric(host) or not _is_name(host))):
        raise Refused("This address has no valid host name, so check that it is typed correctly.")
    if ip is not None and (ip.is_unspecified or ip.is_multicast or ip.is_link_local):
        raise Refused("This address cannot be used, because it does not name one computer.")
    if port == 0:
        raise Refused("This address cannot be used, so check the port number.")
    path = parts.path
    if not _PATH.fullmatch(path) or any(p in (".", "..") for p in path.split("/")):
        raise Refused("The path of this address has characters that cannot be used.")
    local = is_local(host)
    if scheme == "http" and not local:
        raise Refused(
            "Plain http is only for a model on your own computer or network, so use https."
        )
    return Address(scheme, host, port, path, local)
