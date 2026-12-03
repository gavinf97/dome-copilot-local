"""The one place where the app keeps and finds the keys for model services.

A key that a person saves goes to the system keyring (Keychain on macOS, Credential Manager on
Windows, Secret Service on Linux) through the `keyring` package, or is held in memory until the
app stops when there is no keyring. A key can also come from the environment variable
DOME_COPILOT_KEY_<ID>, named by `envnames.key_env_name`, or from the same name in a .env file.

`KeyStore.get` looks in that order: the saved key, then the environment, then .env. A key typed
for one run comes before all of them, and the server sees to that. A key is never logged, and
`repr` never shows it.
"""

import contextlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..envnames import KEY_PREFIX, key_env_name

SERVICE = "dome-copilot-local"
MAX_KEY = 512
_KEY = re.compile(r"[\x21-\x7e]{1,512}")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)")


class KeyStoreError(ValueError):
    """A key could not be kept or read. The message is a sentence to show."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class Store(Protocol):
    """Where saved keys and the Registry token are kept, by name."""

    remembers: bool

    def get(self, name: str) -> str: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class Backend(Protocol):
    """The part of the `keyring` package that is used."""

    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


class MemoryKeys:
    """Keys held until the program stops."""

    remembers = False

    def __init__(self) -> None:
        self._keys: dict[str, str] = {}

    def __repr__(self) -> str:
        return f"MemoryKeys({len(self._keys)} held)"

    def get(self, name: str) -> str:
        return self._keys.get(name, "")

    def set(self, name: str, value: str) -> None:
        self._keys[name] = value

    def delete(self, name: str) -> None:
        self._keys.pop(name, None)


class KeyringKeys:
    """Keys in the system keyring, such as the macOS Keychain or Windows Credential Locker."""

    remembers = True

    def __init__(self, backend: Backend | None = None) -> None:
        if backend is None:
            import keyring

            backend = keyring
        self._keyring = backend

    def __repr__(self) -> str:
        return "KeyringKeys()"

    def get(self, name: str) -> str:
        try:
            return self._keyring.get_password(SERVICE, name) or ""
        except Exception:
            return ""

    def set(self, name: str, value: str) -> None:
        self._keyring.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        with contextlib.suppress(Exception):  # Nothing was there.
            self._keyring.delete_password(SERVICE, name)


def default_keys() -> Store:
    """The system keyring when it works, else memory."""
    try:
        import keyring
        from keyring.backends import fail

        if isinstance(keyring.get_keyring(), fail.Keyring):
            return MemoryKeys()
        # A keyring with no back end raises on first use, so test it once.
        keyring.get_password(SERVICE, "probe")
        return KeyringKeys(keyring)
    except Exception:
        return MemoryKeys()


@dataclass(frozen=True)
class Secret:
    """A key that does not show itself. Call reveal() only to put it in a request header."""

    _value: str = field(repr=False)
    source: str = ""

    def reveal(self) -> str:
        return self._value

    def __str__(self) -> str:
        return "********"

    def __repr__(self) -> str:
        return f"Secret(source={self.source!r})"

    def __format__(self, spec: str) -> str:
        return str(self)


def env_name(provider_id: str) -> str:
    """The environment variable for this provider's key, by the one rule in envnames."""
    if not isinstance(provider_id, str) or not _ID.fullmatch(provider_id):
        raise KeyStoreError("This service name cannot hold a key.")
    return key_env_name(provider_id)


def saved_name(provider_id: str) -> str:
    """The name a provider's key is saved under in the keyring."""
    return f"key:{provider_id}"


def _clean(key: str) -> str:
    key = key.strip()
    if not _KEY.fullmatch(key):
        raise KeyStoreError("This key has spaces or characters that a key cannot have.")
    return key


def read_env_file(path: Path) -> dict[str, str]:
    """The DOME_COPILOT_KEY_ lines of a .env file. Other lines are left alone and not kept."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = _LINE.fullmatch(line)
        if not match or not match.group(1).startswith(KEY_PREFIX):
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        found[match.group(1)] = value
    return found


class KeyStore:
    """Finds a provider's key: the saved one, then the environment, then a .env file."""

    def __init__(
        self,
        saved: Store | None = None,
        *,
        environ: Mapping[str, str] | None = None,
        env_file: Path | None = None,
    ) -> None:
        self.saved = default_keys() if saved is None else saved
        self._environ = environ
        self._env_file = env_file

    def __repr__(self) -> str:
        return f"KeyStore(keyring={self.has_keyring}, env_file={str(self.env_file)!r})"

    @property
    def has_keyring(self) -> bool:
        return bool(getattr(self.saved, "remembers", False))

    @property
    def env_file(self) -> Path:
        # Found when asked, so a server started in a folder reads the .env of that folder.
        return Path.cwd() / ".env" if self._env_file is None else self._env_file

    def get(self, provider_id: str) -> Secret | None:
        name = env_name(provider_id)
        value = self.saved.get(saved_name(provider_id))
        if value:
            return Secret(value, "keyring" if self.has_keyring else "memory")
        return self.outside(provider_id, name)

    def outside(self, provider_id: str, name: str = "") -> Secret | None:
        """The key from the environment or .env, without looking at the saved keys."""
        name = name or env_name(provider_id)
        environ = os.environ if self._environ is None else self._environ
        value = environ.get(name, "")
        if value.strip():
            return Secret(value.strip(), "environment")
        value = read_env_file(self.env_file).get(name, "")
        if value.strip():
            return Secret(value.strip(), ".env")
        return None

    def set(self, provider_id: str, key: str) -> None:
        name = env_name(provider_id)
        key = _clean(key)
        try:
            self.saved.set(saved_name(provider_id), key)
        except Exception:
            raise KeyStoreError(
                f"The keyring did not take the key, so unlock it or set {name} instead."
            ) from None

    def delete(self, provider_id: str) -> None:
        """Takes a saved key away. Keys in the environment or .env stay where they are."""
        env_name(provider_id)
        self.saved.delete(saved_name(provider_id))

    def describe(self, provider_id: str) -> dict[str, Any]:
        """What the page may show: whether there is a key and where it is, never the key."""
        found = self.get(provider_id)
        return {"saved": found is not None, "source": found.source if found else None}
