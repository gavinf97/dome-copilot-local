#!/usr/bin/env python3
"""Builds references/field_guide_v1.md from the DOME Copilot questionnaire.

The questionnaire (`dome-questionnaire.yml`, from IFCA dome-copilot, Apache-2.0) is the one
source of the questions that DOME Copilot asks. Building the guide from it means the app and the
skill ask the same questions. The guide also shows each field's description from DOME schema
v1.0.0.

Usage:
    python3 build_field_guide.py [--questionnaire FILE] [--out FILE] [--check]

Without --questionnaire it looks in the dome-copilot-local repository around the skill, and in an
installed dome_copilot package. With --check it writes nothing and fails when the guide on disk
differs from what it would build. Prints one JSON object on stdout.
"""

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dome_common import (  # noqa: E402
    NULL_TEXT,
    PATHS,
    REFERENCES,
    SCHEMA_PATH,
    SECTION_LABELS,
    SECTIONS,
    SKILL_DIR,
    emit,
    load_json,
)

DEFAULT_OUT = REFERENCES / "field_guide_v1.md"
QUESTIONNAIRE = Path("vendor") / "dome-copilot" / "dome-questionnaire.yml"


def find_questionnaire() -> Path | None:
    repo = SKILL_DIR.parent.parent
    for candidate in (repo / "src" / "dome_copilot" / QUESTIONNAIRE, repo / QUESTIONNAIRE):
        if candidate.is_file():
            return candidate
    try:
        import dome_copilot  # type: ignore

        candidate = Path(dome_copilot.__file__).parent / QUESTIONNAIRE
        if candidate.is_file():
            return candidate
    except ImportError:
        pass
    return None


def _line(text: object) -> str:
    return " ".join(str(text).split())


def build(questionnaire_text: str, schema: dict, source_name: str) -> str:
    import yaml

    data = yaml.safe_load(questionnaire_text) or {}
    found = tuple(
        f"{section}/{field}"
        for section in SECTIONS
        for field in (data.get(section) or {})
    )
    if sorted(found) != sorted(PATHS):
        missing = sorted(set(PATHS) - set(found))
        extra = sorted(set(found) - set(PATHS))
        raise ValueError(f"The questionnaire does not hold the 21 fields: missing {missing}, extra {extra}.")

    digest = hashlib.sha256(questionnaire_text.encode("utf-8")).hexdigest()
    out = [
        "# DOME field guide for schema v1.0.0",
        "",
        "<!-- Built by scripts/build_field_guide.py. Do not edit by hand: change the questionnaire",
        f"     and build again. Source: {source_name}, sha256 {digest} -->",
        "",
        "The questions come from `dome-questionnaire.yml` of IFCA dome-copilot (Apache-2.0),",
        "the same questions DOME Copilot asks. They are quoted as written. The schema line under each",
        "field is its description in DOME schema v1.0.0.",
        "",
        "How to use it:",
        "",
        "- Answer every question of a field in one plain text answer, in the format shown.",
        "- Write `" + NULL_TEXT + "` when the paper says nothing for the field.",
        "- Give each answer a `source`, an exact `quote` from the paper and a `confidence`, as SKILL.md says.",
        "",
        "Fields in order:",
        "",
    ]
    for section, fields in SECTIONS.items():
        out.append(f"- {SECTION_LABELS[section]}: " + ", ".join(f"`{section}/{f}`" for f in fields))
    out.append("")

    publication = data.get("publication") or {}
    if publication:
        out += [
            "## Publication",
            "",
            "Fill these from `resolve_publication.py`, not from the paper. Tags are the one part you write.",
            "",
        ]
        for key, item in publication.items():
            out.append(f"- `publication/{key}` ({_line(item.get('name', key))}): {_line(item.get('description', ''))}")
            if key == "tags":
                for q in item.get("questions") or []:
                    out.append(f"  - Guidance: {_line(q.get('guidance', ''))}")
                    out.append(f"  - Format: {_line(q.get('format', ''))}")
        out.append("")

    props = schema.get("properties", {})
    for section, fields in SECTIONS.items():
        out += [f"## {SECTION_LABELS[section]} (`{section}`)", ""]
        for field in fields:
            item = data[section][field] or {}
            path = f"{section}/{field}"
            schema_text = props.get(section, {}).get("properties", {}).get(field, {}).get("description", "")
            out += [f"### `{path}`: {_line(item.get('name', field))}", ""]
            out.append(_line(item.get("description", "")))
            out.append("")
            if schema_text:
                out += [f"Schema v1.0.0: {_line(schema_text)}", ""]
            for n, q in enumerate(item.get("questions") or [], start=1):
                out.append(f"{n}. {_line(q.get('question', ''))}")
                for label, key in (
                    ("Guidance", "guidance"),
                    ("Format", "format"),
                    ("If there are several", "if_multiples"),
                    ("If missing", "if_missing"),
                ):
                    if q.get(key):
                        out.append(f"   - {label}: {_line(q[key])}")
            out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the v1.0.0 field guide from the DOME Copilot questionnaire.")
    parser.add_argument("--questionnaire", help="Path to dome-questionnaire.yml")
    parser.add_argument("--schema", default=str(SCHEMA_PATH), help="Path to the DOME schema v1.0.0 JSON")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Where to write the guide")
    parser.add_argument("--check", action="store_true", help="Write nothing and fail when the guide is out of date")
    args = parser.parse_args(argv)

    source = Path(args.questionnaire) if args.questionnaire else find_questionnaire()
    if source is None or not source.is_file():
        emit({"ok": False, "error": "No dome-questionnaire.yml was found, so pass --questionnaire."})
        return 2
    try:
        guide = build(source.read_text(encoding="utf-8"), load_json(args.schema), source.name)
    except Exception as exc:  # noqa: BLE001
        emit({"ok": False, "error": str(exc)})
        return 1

    out = Path(args.out)
    if args.check:
        current = out.read_text(encoding="utf-8") if out.is_file() else ""
        same = current == guide
        emit({"ok": same, "out": str(out), "questionnaire": str(source),
              **({} if same else {"error": "The field guide is out of date, so run build_field_guide.py."})})
        return 0 if same else 1
    out.write_text(guide, encoding="utf-8")
    emit({"ok": True, "out": str(out), "questionnaire": str(source), "fields": len(PATHS)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
