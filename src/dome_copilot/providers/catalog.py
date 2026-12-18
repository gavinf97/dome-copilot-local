"""The catalogue of model services in providers.yml, read and checked once.

An entry only fills in an address and how to talk to it. The person still chooses the model, and
any address that providers.address allows can be used without an entry.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from importlib.resources.abc import Traversable
from typing import Any

import yaml

from ..resources import data
from . import address
from .caller import MODEL_ID, Provider

# Read through importlib.resources, so it is found in a wheel and in a frozen app.
CATALOGUE = data("providers", "providers.yml")

ADAPTERS = frozenset({"openai", "anthropic", "ollama"})
JSON_MODES = frozenset({"json_schema", "json_object", "none", "auto"})
TOKENS_FIELDS = frozenset({"max_tokens", "max_completion_tokens", "num_predict"})
KEY_RULES = frozenset({"required", "optional", "none"})
LISTS = frozenset({"openai", "ollama", "none"})
# The adapter writes these itself, so an entry may not change them.
RESERVED = frozenset(
    {"model", "messages", "stream", "response_format", "format", "tools", "system", "output_config"}
)
FIELDS = (
    "id",
    "label",
    "adapter",
    "base_url",
    "json_mode",
    "tokens_field",
    "extra_body",
    "key",
    "key_url",
    "local",
    "list_models",
    "notes",
)
OPTIONAL = ("suggested", "docs", "main", "open_list", "known", "stream", "embed_model")
MAX_KNOWN = 10
CUSTOM_ID = "custom"

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_PLACE = re.compile(r"\{([a-z]{1,20})\}")
_PART = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class CatalogueError(ValueError):
    """providers.yml is not as it should be. The message names the entry and the field."""


@dataclass(frozen=True)
class Suggested:
    model: str
    checked: date


@dataclass(frozen=True)
class Known:
    models: tuple[str, ...]
    checked: date


@dataclass(frozen=True)
class Entry:
    id: str
    label: str
    adapter: str
    base_url: str
    json_mode: str
    tokens_field: str
    extra_body: dict[str, Any]
    key: str
    key_url: str
    local: bool
    list_models: str
    notes: str
    suggested: Suggested | None = None
    docs: str = ""
    main: bool = False
    open_list: bool = False
    known: Known | None = None
    stream: bool = False
    embed_model: str | None = None
    places: tuple[str, ...] = field(default=())

    @property
    def custom(self) -> bool:
        return self.id == CUSTOM_ID

    def address(self, typed: str = "", **places: str) -> str:
        """The address to call. Raises address.Refused with a sentence to show.

        A typed address is used for the custom entry, and for a local service, which may run on
        another port or computer. For a cloud service that steps down (json_mode auto), a typed
        path on the same host is kept, as DOME Registry v3 does. Otherwise a company has one
        address and a typed one changes nothing. Each {word} is filled from `places`, or read from
        a typed address that follows the pattern of base_url, as the page sends it.
        """
        if self.custom or (typed and self.local):
            url = address.check(typed).url
            if self.adapter == "ollama" and url.endswith("/v1"):
                # The native API lives at the root, and /v1 is Ollama's OpenAI-style address.
                url = url.removesuffix("/v1")
            return url
        if typed and self.places and not places:
            places = self._places_in(address.check(typed).url)
        if typed and not self.places and self.json_mode == "auto":
            found = address.check(typed)
            base = address.check(self.base_url)
            if (found.scheme, found.host, found.port) == (base.scheme, base.host, base.port):
                return found.url if found.path.startswith(base.path) else base.url + found.path
        url = self.base_url
        for name in self.places:
            value = places.get(name, "").strip().lower()
            if not _PART.fullmatch(value):
                raise address.Refused(f"Type the {name} name, using letters, digits and hyphens.")
            url = url.replace("{" + name + "}", value)
        return address.check(url).url

    def _places_in(self, url: str) -> dict[str, str]:
        """The parts of a typed address that fill the {word} parts of base_url, if it fits."""
        pattern = ""
        for number, piece in enumerate(_PLACE.split(self.base_url)):
            pattern += f"(?P<{piece}>[^./]+)" if number % 2 else re.escape(piece)
        found = re.fullmatch(pattern, url, re.IGNORECASE)
        return found.groupdict() if found else {}

    def provider(self, typed: str = "", **places: str) -> Provider:
        """The profile for providers.caller. With json_mode auto it is the one that steps down."""
        return Provider(
            self.id,
            self.label,
            self.adapter,
            self.address(typed, **places),
            json_mode="json_schema" if self.json_mode == "auto" else self.json_mode,
            tokens_field=self.tokens_field,
            body=dict(self.extra_body),
            generic=self.json_mode == "auto",
            stream=self.stream,
            embed_model=self.embed_model,
        )


@dataclass(frozen=True)
class Catalogue:
    checked: date
    entries: tuple[Entry, ...]

    def get(self, entry_id: str) -> Entry:
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        raise KeyError(entry_id)

    def known_by_host(self) -> dict[str, Provider]:
        """Fixed https cloud addresses by host, in the shape that caller.provider_for takes."""
        known: dict[str, Provider] = {}
        for entry in self.entries:
            if entry.custom or entry.local or entry.places:
                continue
            found = address.check(entry.base_url)
            if found.scheme == "https" and found.port is None:
                known[found.host] = entry.provider()
        return known


def _fail(where: str, words: str) -> CatalogueError:
    return CatalogueError(f"providers.yml, {where}: {words}")


def _text(raw: dict[str, Any], name: str, where: str, *, empty: bool = True) -> str:
    value = raw.get(name)
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise _fail(where, f"{name} must be a{'' if empty else ' non-empty'} string")
    if len(value) > 500 or not value.isprintable():
        raise _fail(where, f"{name} is too long or has characters that cannot be shown")
    return value


def _choice(raw: dict[str, Any], name: str, allowed: frozenset[str], where: str) -> str:
    value = raw.get(name)
    if value not in allowed:
        raise _fail(where, f"{name} must be one of {', '.join(sorted(allowed))}")
    return value


def _https(url: str, name: str, where: str) -> None:
    if url and not (url.startswith("https://") and address.check(url).scheme == "https"):
        raise _fail(where, f"{name} must be an https address")


def _base_url(raw: dict[str, Any], entry_id: str, local: bool, where: str) -> tuple[str, tuple]:
    url = _text(raw, "base_url", where)
    if entry_id == CUSTOM_ID:
        if url:
            raise _fail(where, "the custom entry has no base_url, because the person types it")
        return url, ()
    if not url:
        raise _fail(where, "base_url is missing")
    places = tuple(dict.fromkeys(_PLACE.findall(url)))
    sample = _PLACE.sub("example", url)
    if "{" in sample or "}" in sample:
        raise _fail(where, "base_url may only hold {word} parts")
    try:
        found = address.check(sample)
    except address.Refused as refused:
        raise _fail(where, f"base_url is refused: {refused.message}") from None
    if found.url != sample:
        raise _fail(where, "base_url must be written in its plain form, without a final slash")
    if local != found.local:
        raise _fail(where, "local must be true exactly when base_url is on this computer")
    if places and found.scheme != "https":
        raise _fail(where, "an address with parts to fill in must use https")
    host_part = url.split("://", 1)[-1].split("/", 1)[0]
    if len(_PLACE.findall(host_part)) != len(_PLACE.findall(url)):
        raise _fail(where, "only the host name may hold parts to fill in")
    return url, places


def _extra_body(raw: dict[str, Any], where: str) -> dict[str, Any]:
    body = raw.get("extra_body")
    if not isinstance(body, dict) or not all(isinstance(k, str) for k in body):
        raise _fail(where, "extra_body must be a mapping")
    clash = RESERVED & set(body)
    if clash:
        raise _fail(where, f"extra_body may not set {', '.join(sorted(clash))}")
    options = body.get("options")
    if options is not None and (
        not isinstance(options, dict) or {"num_ctx", "num_predict"} & set(options)
    ):
        raise _fail(where, "extra_body options may not set num_ctx or num_predict")
    return body


def _suggested(raw: dict[str, Any], where: str) -> Suggested | None:
    value = raw.get("suggested")
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"model", "checked"}:
        raise _fail(where, "suggested must have model and checked, and nothing else")
    model = value["model"]
    if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
        raise _fail(where, "suggested model is not a valid model name")
    return Suggested(model, _day(value["checked"], "suggested", where))


def _day(checked: Any, name: str, where: str) -> date:
    try:
        return checked if isinstance(checked, date) else date.fromisoformat(str(checked))
    except ValueError:
        raise _fail(where, f"{name} checked must be a date such as 2026-12-02") from None


def _known(raw: dict[str, Any], where: str) -> Known | None:
    value = raw.get("known")
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"models", "checked"}:
        raise _fail(where, "known must have models and checked, and nothing else")
    names = value["models"]
    if not isinstance(names, list) or not 0 < len(names) <= MAX_KNOWN:
        raise _fail(where, f"known models must be a list of 1 to {MAX_KNOWN} names")
    if not all(isinstance(n, str) and MODEL_ID.fullmatch(n) for n in names):
        raise _fail(where, "known models has a name that is not a valid model name")
    return Known(tuple(names), _day(value["checked"], "known", where))


def _embed_model(raw: dict[str, Any], adapter: str, where: str) -> str | None:
    value = raw.get("embed_model")
    if value is None:
        return None
    if not isinstance(value, str) or not MODEL_ID.fullmatch(value):
        raise _fail(where, "embed_model is not a valid model name")
    if adapter != "openai":
        raise _fail(where, "embed_model goes with the openai adapter, and only there")
    return value


def _flag(raw: dict[str, Any], name: str, where: str) -> bool:
    value = raw.get(name, False)
    if not isinstance(value, bool):
        raise _fail(where, f"{name} must be true or false")
    return value


def _entry(raw: Any, number: int) -> Entry:
    if not isinstance(raw, dict):
        raise _fail(f"entry {number}", "each entry must be a mapping")
    entry_id = raw.get("id")
    if not isinstance(entry_id, str) or not _ID.fullmatch(entry_id):
        raise _fail(f"entry {number}", "id must be lower case letters, digits and hyphens")
    where = entry_id
    missing = [f for f in FIELDS if f not in raw]
    if missing:
        raise _fail(where, f"missing {', '.join(missing)}")
    unknown = set(raw) - set(FIELDS) - set(OPTIONAL)
    if unknown:
        raise _fail(where, f"unknown field {', '.join(sorted(unknown))}")
    adapter = _choice(raw, "adapter", ADAPTERS, where)
    json_mode = _choice(raw, "json_mode", JSON_MODES, where)
    tokens_field = _choice(raw, "tokens_field", TOKENS_FIELDS, where)
    if (adapter == "ollama") != (tokens_field == "num_predict"):
        raise _fail(where, "tokens_field num_predict goes with the ollama adapter, and only there")
    if adapter == "anthropic" and (tokens_field != "max_tokens" or json_mode != "json_schema"):
        raise _fail(where, "the anthropic adapter uses max_tokens and json_schema")
    stream = _flag(raw, "stream", where)
    if stream and adapter != "openai":
        raise _fail(where, "stream goes with the openai adapter, and only there")
    key = _choice(raw, "key", KEY_RULES, where)
    if adapter == "anthropic" and key != "required":
        raise _fail(where, "the anthropic adapter needs a key")
    local = raw.get("local")
    if not isinstance(local, bool):
        raise _fail(where, "local must be true or false")
    base_url, places = _base_url(raw, entry_id, local, where)
    key_url = _text(raw, "key_url", where)
    _https(key_url, "key_url", where)
    if key == "required" and not key_url:
        raise _fail(where, "a service that needs a key must say where to get one in key_url")
    docs = raw.get("docs", "")
    if not isinstance(docs, str):
        raise _fail(where, "docs must be a string")
    _https(docs, "docs", where)
    list_models = _choice(raw, "list_models", LISTS, where)
    if list_models == "ollama" and adapter != "ollama":
        raise _fail(where, "list_models ollama goes with the ollama adapter")
    return Entry(
        id=entry_id,
        label=_text(raw, "label", where, empty=False),
        adapter=adapter,
        base_url=base_url,
        json_mode=json_mode,
        tokens_field=tokens_field,
        extra_body=_extra_body(raw, where),
        key=key,
        key_url=key_url,
        local=local,
        list_models=list_models,
        notes=_text(raw, "notes", where),
        suggested=_suggested(raw, where),
        docs=docs,
        main=_flag(raw, "main", where),
        open_list=_flag(raw, "open_list", where),
        known=_known(raw, where),
        stream=stream,
        embed_model=_embed_model(raw, adapter, where),
        places=places,
    )


def parse(text: str) -> Catalogue:
    """Reads the text of a catalogue. Raises CatalogueError at the first fault."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise CatalogueError("providers.yml is not valid YAML") from None
    if not isinstance(data, dict) or set(data) != {"checked", "providers"}:
        raise CatalogueError("providers.yml must have checked and providers, and nothing else")
    checked = data["checked"]
    try:
        day = checked if isinstance(checked, date) else date.fromisoformat(str(checked))
    except ValueError:
        raise CatalogueError("providers.yml, checked must be a date") from None
    raw_entries = data["providers"]
    if not isinstance(raw_entries, list) or not raw_entries:
        raise CatalogueError("providers.yml, providers must be a list")
    entries = tuple(_entry(raw, n) for n, raw in enumerate(raw_entries, 1))
    ids = [e.id for e in entries]
    doubled = sorted({i for i in ids if ids.count(i) > 1})
    if doubled:
        raise CatalogueError(f"providers.yml, the id {', '.join(doubled)} is used twice")
    if CUSTOM_ID not in ids:
        raise CatalogueError("providers.yml must have the custom entry")
    hosts: dict[str, str] = {}
    for entry in entries:
        if entry.custom or entry.local or entry.places:
            continue
        host = address.check(entry.base_url).host
        if host in hosts:
            raise CatalogueError(f"providers.yml, {entry.id} has the same host as {hosts[host]}")
        hosts[host] = entry.id
    return Catalogue(day, entries)


@lru_cache(maxsize=1)
def load(path: Traversable = CATALOGUE) -> Catalogue:
    return parse(path.read_text(encoding="utf-8"))
