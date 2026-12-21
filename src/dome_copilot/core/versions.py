"""The version of each mode's prompt files, and the check that every change has a new one.

A mode's version.json holds its version and two hashes: one of the files the mode reads, and one
of every prompt and answer form the code builds from them. A change to a prompt file, a setting or
the code that builds a prompt changes a hash, and the tests fail until the version and the
changelog are new too. Run this module to see the hashes.
"""

import hashlib
import json
import re
from typing import Any

from . import modes, promptfiles, prompts, prompts_large, prompts_short_context
from .fields import PATHS, SECTIONS

FOLDERS = {
    modes.LARGE.id: ("shared", "large"),
    modes.SMALL.id: ("shared", "small"),
    modes.SHORT_CONTEXT.id: ("shared", "short-context"),
    modes.DETAILS: ("shared", "details"),
}
_ROWS = [{"path": "dataset/splits", "value": "- **A**: b", "quote": "q", "quoteFound": True}]
_SEMVER = re.compile(r"\d+\.\d+\.\d+")


def _digest(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def files_hash(mode: str) -> str:
    found = {
        f"{folder}/{name}": promptfiles.raw(f"{folder}/{name}")
        for folder in FOLDERS[mode]
        for name in promptfiles.names(folder)
        if name not in promptfiles.NOT_PROMPT
    }
    return _digest(found)


def rendered(mode: str) -> dict[str, Any]:
    """Every prompt and answer form a run of the mode can send."""
    strict = mode != modes.DETAILS and promptfiles.settings(mode)["strict_check"]
    if mode == modes.DETAILS:
        out: dict[str, Any] = {"system": prompts.details_system_prompt()}
        out["check"] = prompts.gate_task(False)
        out["check:form"] = prompts.gate_schema()
        for s in SECTIONS:
            out[f"section:{s}"] = prompts.details_task(s)
            out[f"form:{s}"] = prompts.details_schema(s)
    else:
        out = {"system": prompts.system_prompt()}
    out["retry"] = prompts.RETRY_LINE
    if mode == modes.SMALL.id:
        out["check"] = prompts.gate_task(strict)
        out["check:form"] = prompts.gate_schema()
        for s in SECTIONS:
            out[f"section:{s}"] = prompts.section_task(s)
            out[f"form:{s}"] = prompts.section_schema(s)
    if mode == modes.LARGE.id:
        out["check"] = prompts_large.gate_task(strict)
        out["check:form"] = prompts_large.gate_schema()
        out["draft"] = prompts_large.draft_all_task()
        out["draft:form"] = prompts_large.draft_all_schema()
        out["final"] = prompts_large.review_task(_ROWS)
        out["final:form"] = prompts_large.review_schema()
        for s in SECTIONS:
            out[f"section:{s}"] = prompts_large.section_task(s)
            out[f"form:{s}"] = prompts.section_schema(s)
    if mode == modes.SHORT_CONTEXT.id:
        for publication in (False, True):
            out[f"card:{publication}"] = prompts_short_context.card_task(publication)
            out[f"card:form:{publication}"] = prompts_short_context.card_schema(publication)
        for path in PATHS:
            out[f"field:{path}"] = prompts_short_context.field_task(path, "CARD")
            out[f"field:form:{path}"] = prompts_short_context.field_schema(path)
            out[f"search:{path}"] = prompts_short_context.field_query(path)
        cards = prompts_short_context.CARD_QUERIES
        out["search:card"] = [prompts_short_context.query(q) for q in cards]
    return out


def rendered_hash(mode: str) -> str:
    return _digest(rendered(mode))


def current(mode: str) -> dict[str, str]:
    return {"files": files_hash(mode), "rendered": rendered_hash(mode)}


def problems() -> list[str]:
    """What is out of step: a hash that changed without a new version, or a changelog behind."""
    found = []
    for mode in FOLDERS:
        recorded = promptfiles.load(f"{mode}/version.json")
        version = recorded.get("version", "")
        if not _SEMVER.fullmatch(version):
            found.append(f"{mode}: version {version!r} is not MAJOR.MINOR.PATCH")
        for kind, value in current(mode).items():
            if recorded.get(kind) != value:
                found.append(f"{mode}: the {kind} hash is {value}; give the mode a new version")
        heading = re.search(r"^## (\S+)", promptfiles.raw(f"{mode}/CHANGELOG.md"), re.M)
        if not heading or heading.group(1) != version:
            found.append(f"{mode}: the first entry of CHANGELOG.md is not {version}")
    return found


if __name__ == "__main__":
    print(json.dumps({mode: current(mode) for mode in FOLDERS}, indent=2))
    for problem in problems():
        print(problem)
