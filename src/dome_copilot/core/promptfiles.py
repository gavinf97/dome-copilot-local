"""The prompt files of each mode, in the prompts folder next to this file.

The words a model is given and the settings that shape each call live there, one folder for each
mode, with a version and a changelog. See prompts/README.md.
"""

import json
from functools import cache
from importlib.resources import files
from typing import Any

ROOT = files(__package__).joinpath("prompts")
# Files that describe a folder and are never part of a prompt.
NOT_PROMPT = frozenset({"version.json", "CHANGELOG.md"})


@cache
def raw(path: str) -> str:
    """A file as it is in git. Windows line ends, from a checkout on Windows, are made plain."""
    return ROOT.joinpath(*path.split("/")).read_text(encoding="utf-8").replace("\r\n", "\n")


def text(path: str) -> str:
    return raw(path).strip()


@cache
def _template(path: str) -> Any:
    # Imported here, so that a module that only needs the names of the modes, such as the relay
    # through its settings, holds no template engine.
    from jinja2 import StrictUndefined
    from jinja2.sandbox import SandboxedEnvironment

    environment = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    return environment.from_string(text(path))


def render(path: str, /, **values: Any) -> str:
    """A .jinja file with its {{ name }} places filled in."""
    return _template(path).render(**values)


@cache
def load(path: str) -> Any:
    """A .json file. The value is shared: copy it before changing it."""
    return json.loads(raw(path))


def settings(folder: str) -> dict[str, Any]:
    return load(f"{folder}/settings.json")


def names(folder: str) -> list[str]:
    """The files of a folder, by name."""
    return sorted(f.name for f in ROOT.joinpath(folder).iterdir() if f.is_file())
