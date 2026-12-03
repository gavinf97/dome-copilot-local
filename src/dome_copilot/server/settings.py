"""Settings kept on this computer: the chosen provider, model and addresses, and the keys.

Plain settings go to a small JSON file in the user's settings folder. Keys and the Registry token
are written only: they go to the system keyring when the `keyring` package is installed, or are
kept in memory until the program stops. They are never written to the settings file, never
returned to the page and never logged. An environment variable can also supply one, for Docker.
"""

import contextlib
import json
import os
import re
import sys
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from .. import envnames

SERVICE = "dome-copilot-local"
REGISTRY_TOKEN = "registry-token"  # noqa: S105 - a keyring entry name
PLAIN = ("provider", "model", "baseUrl", "registryUrl", "pipeline", "noticeSeen")
MAX_TEXT = 500
MAX_KEY = 512
_KEY = re.compile(r"[\x21-\x7e]{1,512}")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_TOKEN = re.compile(r"drs_[A-Za-z0-9_-]{8,200}")


class BadSettings(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class KeyStore(Protocol):
    def get(self, name: str) -> str: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class MemoryKeys:
    """Keys held until the program stops."""

    remembers = False

    def __init__(self) -> None:
        self._keys: dict[str, str] = {}

    def get(self, name: str) -> str:
        return self._keys.get(name, "")

    def set(self, name: str, value: str) -> None:
        self._keys[name] = value

    def delete(self, name: str) -> None:
        self._keys.pop(name, None)


class KeyringKeys:
    """Keys in the system keyring, such as the macOS Keychain or Windows Credential Locker."""

    remembers = True

    def __init__(self) -> None:
        import keyring

        self._keyring = keyring

    def get(self, name: str) -> str:
        try:
            return self._keyring.get_password(SERVICE, name) or ""
        except Exception:
            return ""

    def set(self, name: str, value: str) -> None:
        self._keyring.set_password(SERVICE, name, value)

    def delete(self, name: str) -> None:
        with contextlib.suppress(Exception):
            self._keyring.delete_password(SERVICE, name)


def default_keys() -> KeyStore:
    try:
        store = KeyringKeys()
        # A keyring with no back end raises on first use, so test it once.
        store.get("probe")
        return store
    except Exception:
        return MemoryKeys()


def settings_folder() -> Path:
    given = os.environ.get(envnames.HOME)
    if given:
        return Path(given)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "dome-copilot"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "dome-copilot"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dome-copilot"


class SettingsStore:
    def __init__(self, path: Path | None = None, keys: KeyStore | None = None) -> None:
        self.path = path if path is not None else settings_folder() / "settings.json"
        self.keys = keys if keys is not None else default_keys()
        self._lock = threading.Lock()
        self._plain: dict[str, Any] = {}
        # Only the names of providers that have a key, so the page can say so. Never the keys.
        self._with_key: set[str] = set()
        # The ids of the providers in the list. The server sets it, so that a key in the
        # environment is found by the same rule it is read with.
        self.provider_ids: Callable[[], Iterable[str]] = lambda: ()
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self._plain = {k: data[k] for k in PLAIN if k in data}
        named = data.get("keysFor")
        if isinstance(named, list):
            self._with_key = {n for n in named if isinstance(n, str) and _ID.fullmatch(n)}

    def _save(self) -> None:
        data = dict(self._plain)
        if getattr(self.keys, "remembers", False):
            data["keysFor"] = sorted(self._with_key)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".tmp")
        part.write_text(json.dumps(data, indent=2), encoding="utf-8")
        with contextlib.suppress(OSError):
            part.chmod(0o600)
        part.replace(self.path)

    def key_for(self, provider: str) -> str:
        """The saved key, or the one in DOME_COPILOT_KEY_<ID> when none is saved."""
        return self.keys.get(f"key:{provider}") or os.environ.get(
            envnames.key_env_name(provider), ""
        )

    def registry_token(self) -> str:
        return self.keys.get(REGISTRY_TOKEN) or os.environ.get(envnames.REGISTRY_TOKEN, "")

    def registry_url(self) -> str:
        """The saved Registry address, or the one in DOME_COPILOT_REGISTRY_URL."""
        saved = self._plain.get("registryUrl", "")
        return saved or os.environ.get(envnames.REGISTRY_URL, "").strip()

    def get(self, name: str, default: Any = None) -> Any:
        return self._plain.get(name, default)

    def public(self) -> dict[str, Any]:
        """What the page may see. A key or token appears only as whether it is set."""
        named = set(self._with_key)
        named |= {p for p in self.provider_ids() if os.environ.get(envnames.key_env_name(p))}
        return {
            "provider": self._plain.get("provider", ""),
            "model": self._plain.get("model", ""),
            "baseUrl": self._plain.get("baseUrl", ""),
            "registryUrl": self.registry_url(),
            "pipeline": self._plain.get("pipeline", "2"),
            "noticeSeen": bool(self._plain.get("noticeSeen", False)),
            "keysSet": sorted(p for p in named if self.key_for(p)),
            "registryTokenSet": bool(self.registry_token()),
            "keysRemembered": bool(getattr(self.keys, "remembers", False)),
        }

    def update(self, data: dict[str, Any]) -> dict[str, Any]:
        """Changes what is given and keeps the rest. An empty key or token removes it."""
        with self._lock:
            plain = dict(self._plain)
            for name in PLAIN:
                if name not in data:
                    continue
                value = data[name]
                if name == "noticeSeen":
                    if not isinstance(value, bool):
                        raise BadSettings("noticeSeen must be true or false.")
                elif name == "pipeline":
                    if value not in ("1", "2"):
                        raise BadSettings("The pipeline is 1 or 2.")
                elif not isinstance(value, str) or len(value) > MAX_TEXT:
                    raise BadSettings(f"{name} must be text of up to {MAX_TEXT} characters.")
                elif (
                    name in ("baseUrl", "registryUrl")
                    and value
                    and not re.match(r"^https?://", value)
                ):
                    raise BadSettings("An address starts with https:// or http://.")
                plain[name] = value.strip() if isinstance(value, str) else value
            keys = data.get("keys", {})
            if not isinstance(keys, dict) or len(keys) > 50:
                raise BadSettings("keys must map a provider to its key.")
            for provider, key in keys.items():
                if not isinstance(provider, str) or not _ID.fullmatch(provider):
                    raise BadSettings("Unknown provider name.")
                if not isinstance(key, str) or (key and not _KEY.fullmatch(key.strip())):
                    raise BadSettings("A key is one line of up to 512 characters with no spaces.")
            token = data.get("registryToken")
            if token is not None and (
                not isinstance(token, str) or (token and not _TOKEN.fullmatch(token.strip()))
            ):
                raise BadSettings("A Registry token starts with drs_.")
            # Everything is checked, so now change it.
            self._plain = plain
            for provider, key in keys.items():
                if key.strip():
                    self.keys.set(f"key:{provider}", key.strip())
                    self._with_key.add(provider)
                else:
                    self.keys.delete(f"key:{provider}")
                    self._with_key.discard(provider)
            if token is not None:
                if token.strip():
                    self.keys.set(REGISTRY_TOKEN, token.strip())
                else:
                    self.keys.delete(REGISTRY_TOKEN)
            self._save()
            return self.public()
