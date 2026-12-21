"""Settings kept on this computer: the chosen provider, model and addresses, and the keys.

Plain settings go to a small JSON file in the user's settings folder. Keys and the Registry token
are written only: they go to the system keyring when the `keyring` package is installed, or are
kept in memory until the program stops. They are never written to the settings file, never
returned to the page and never logged. An environment variable or a .env file can also supply a
key, for Docker. `providers/keys.py` is the one place that keeps and finds keys.
"""

import contextlib
import json
import os
import re
import sys
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .. import envnames
from ..core import modes
from ..providers.keys import KeyringKeys as KeyringKeys
from ..providers.keys import KeyStore, KeyStoreError, Store, default_keys
from ..providers.keys import MemoryKeys as MemoryKeys
from ..registry.deposit import is_any_token

REGISTRY_TOKEN = "registry-token"  # noqa: S105 - a keyring entry name
PLAIN = ("provider", "model", "baseUrl", "registryUrl", "mode", "noticeSeen", "contextCap")
# The context limit a person may set for Ollama, in tokens.
MIN_CAP = 4096
MAX_CAP = 10_000_000
MAX_TEXT = 500
MAX_KEY = 512
_KEY = re.compile(r"[\x21-\x7e]{1,512}")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


class BadSettings(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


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
    def __init__(self, path: Path | None = None, keys: Store | None = None) -> None:
        self.path = path if path is not None else settings_folder() / "settings.json"
        self.keys = keys if keys is not None else default_keys()
        self._found = KeyStore(self.keys)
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
        # Saved before the modes had names: the pipeline number.
        older = modes.of(data.get("pipeline"))
        if "mode" not in self._plain and older is not None:
            self._plain["mode"] = older.id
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
        """The saved key, else DOME_COPILOT_KEY_<ID> in the environment, else in .env."""
        try:
            found = self._found.get(provider)
        except KeyStoreError:
            return ""
        return found.reveal() if found else ""

    def _outside(self, provider: str) -> bool:
        try:
            return self._found.outside(provider) is not None
        except KeyStoreError:
            return False

    def registry_token(self) -> str:
        return self.keys.get(REGISTRY_TOKEN) or os.environ.get(envnames.REGISTRY_TOKEN, "")

    def registry_url(self) -> str:
        """The saved Registry address, or the one in DOME_COPILOT_REGISTRY_URL."""
        saved = self._plain.get("registryUrl", "")
        return saved or os.environ.get(envnames.REGISTRY_URL, "").strip()

    def registry_for(self, asked: str) -> str:
        """The Registry address for one request: the one on the page, else the saved one."""
        return asked or self.registry_url()

    def registry_kind(self) -> str:
        """Which Registry the token guide is for, from DOME_COPILOT_REGISTRY_KIND: "v1" (the
        current Registry, deposition tokens) unless it says "v3" (personal tokens)."""
        return registry_kind()

    def get(self, name: str, default: Any = None) -> Any:
        return self._plain.get(name, default)

    def public(self) -> dict[str, Any]:
        """What the page may see. A key or token appears only as whether it is set."""
        named = set(self._with_key)
        named |= {p for p in self.provider_ids() if self._outside(p)}
        return {
            "provider": self._plain.get("provider", ""),
            "model": self._plain.get("model", ""),
            "baseUrl": self._plain.get("baseUrl", ""),
            "registryUrl": self.registry_url(),
            "mode": self._plain.get("mode", modes.LARGE.id),
            "noticeSeen": bool(self._plain.get("noticeSeen", False)),
            "contextCap": self._plain.get("contextCap"),
            "keysSet": sorted(p for p in named if self.key_for(p)),
            "registryTokenSet": bool(self.registry_token()),
            "registryKind": self.registry_kind(),
            "keysRemembered": bool(getattr(self.keys, "remembers", False)),
        }

    def update(self, data: dict[str, Any]) -> dict[str, Any]:
        """Changes what is given and keeps the rest. An empty key or token removes it."""
        with self._lock:
            plain = dict(self._plain)
            if "pipeline" in data and "mode" not in data:
                data = {**data, "mode": data["pipeline"]}
            for name in PLAIN:
                if name not in data:
                    continue
                value = data[name]
                if name == "contextCap":
                    if value is not None and (
                        isinstance(value, bool)
                        or not isinstance(value, int)
                        or not MIN_CAP <= value <= MAX_CAP
                    ):
                        raise BadSettings(
                            f"The context limit is a whole number of tokens from {MIN_CAP}."
                        )
                elif name == "noticeSeen":
                    if not isinstance(value, bool):
                        raise BadSettings("noticeSeen must be true or false.")
                elif name == "mode":
                    found = modes.of(value) if isinstance(value, str) else None
                    if found is None:
                        raise BadSettings("The mode is large, small or short-context.")
                    value = found.id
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
                not isinstance(token, str) or (token and not is_any_token(token))
            ):
                raise BadSettings(
                    "A Registry token is drs_ or dome_ and 43 letters, digits, - or _, so copy "
                    "it again."
                )
            # Everything is checked, so now change it. The token goes first, so that a locked
            # keyring refuses it before anything else has changed.
            if token is not None:
                if token.strip():
                    try:
                        self.keys.set(REGISTRY_TOKEN, token.strip())
                    except Exception:
                        raise BadSettings(
                            "The keyring did not take the Registry token, so unlock it or set "
                            f"{envnames.REGISTRY_TOKEN} instead."
                        ) from None
                else:
                    self.keys.delete(REGISTRY_TOKEN)
            for provider, key in keys.items():
                if key.strip():
                    try:
                        self._found.set(provider, key)
                    except KeyStoreError as error:
                        raise BadSettings(error.message) from None
                    self._with_key.add(provider)
                else:
                    self._found.delete(provider)
                    self._with_key.discard(provider)
            self._plain = plain
            self._save()
            return self.public()


def registry_kind() -> str:
    """ "v3" when DOME_COPILOT_REGISTRY_KIND says so, else "v1", the current Registry."""
    kind = os.environ.get(envnames.REGISTRY_KIND, "").strip().lower()
    return "v3" if kind == "v3" else "v1"
