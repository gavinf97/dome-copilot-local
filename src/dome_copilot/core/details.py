"""The optional details, read from schema/details, as in decision 0003 of DOME Registry v3."""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from ..resources import data
from .fields import PATHS, SECTIONS

FOLDER = data("schema", "details")
LOCK = data("schema", "details.lock.json")
TYPES = ("yes_no", "integer", "text", "text_list", "url_list", "licence_list")


@dataclass(frozen=True)
class Detail:
    path: str
    key: str
    type: str
    label: str
    help: str

    @property
    def name(self) -> str:
        return f"{self.path}/{self.key}"


@dataclass(frozen=True)
class Schema:
    version: str
    details: tuple[Detail, ...]
    limits: dict[str, dict[str, Any]]

    def section(self, name: str) -> tuple[Detail, ...]:
        return tuple(d for d in self.details if d.path.split("/")[0] == name)


class SchemaChanged(Exception):
    """The file is not the one this code was tested with."""


def read(folder: Path | Traversable, lock: dict[str, str]) -> Schema:
    version = (folder / "CURRENT").read_text(encoding="utf-8").strip()
    if version != f"v{lock['version']}":
        raise SchemaChanged("schema/details/CURRENT names another version")
    data = (folder / version / "details.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != lock["sha256"]:
        raise SchemaChanged("details.json is not the file in details.lock.json")
    content = json.loads(data)
    details = tuple(
        Detail(g["path"], d["key"], d["type"], d["label"], d["help"])
        for g in content["groups"]
        for d in g["details"]
    )
    if any(d.path not in PATHS or d.type not in TYPES for d in details):
        raise SchemaChanged("details.json has a path or type this code does not know")
    if any(not any(d.path.startswith(f"{s}/") for d in details) for s in SECTIONS):
        raise SchemaChanged("details.json leaves out a section")
    return Schema(content["version"], details, content["types"])


@lru_cache(maxsize=1)
def schema() -> Schema:
    """Read once. A changed file stops the run before any call."""
    return read(FOLDER, json.loads(LOCK.read_text(encoding="utf-8")))
