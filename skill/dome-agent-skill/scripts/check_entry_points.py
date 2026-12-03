#!/usr/bin/env python3
"""Checks that the files other agents read still point to SKILL.md and agree with it.

The one set of instructions is SKILL.md. Each agent finds it through its own file:

    AGENTS.md                              Codex and other agents that read AGENTS.md
    GEMINI.md, gemini-extension.json       Gemini CLI
    .cursor/rules/dome-agent-skill.mdc     Cursor
    .claude-plugin/marketplace.json        Claude Code marketplace, at the repository root
    <skill-dir>/.claude-plugin/plugin.json Claude Code plugin, beside SKILL.md

AGENTS.md, GEMINI.md and the Cursor rule each hold the same block between
`<!-- dome-agent-skill:start -->` and `<!-- dome-agent-skill:end -->`, built from SKILL.md. Other
text in those files is left alone. The names, versions and descriptions in the JSON files must
match SKILL.md and each other.

Usage:
    python3 check_entry_points.py [--repo DIR] [--entry-root DIR] [--fix]

--repo is the repository root (default: two folders above the skill). --entry-root is where the
entry files are (default: the repository root). --fix rewrites the blocks and the Cursor
description from SKILL.md. Prints one JSON object on stdout. Exit code 0 when all agree, 1 when
not. Run it in CI.
"""

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
START = "<!-- dome-agent-skill:start -->"
END = "<!-- dome-agent-skill:end -->"
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CURSOR_RULE = Path(".cursor") / "rules" / "dome-agent-skill.mdc"


def frontmatter(text: str) -> tuple[dict, str]:
    import yaml

    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not match:
        return {}, text
    return yaml.safe_load(match.group(1)) or {}, match.group(2)


def one_line(text: object) -> str:
    return " ".join(str(text or "").split())


def block(name: str, description: str, skill_path: str) -> str:
    """The text every agent's file holds. Built from SKILL.md, so it cannot drift."""
    return "\n".join([
        START,
        f"## DOME agent skill (`{name}`)",
        "",
        f"Read `{skill_path}/SKILL.md` and follow it step by step when this applies:",
        "",
        f"> {one_line(description)}",
        "",
        f"Paths are from the root of this repository, and `<skill-dir>` in SKILL.md means",
        f"`{skill_path}`. SKILL.md is the one set of instructions, so always read it from there.",
        END,
    ])


def replace_block(text: str, new_block: str) -> str:
    if START in text and END in text:
        before, rest = text.split(START, 1)
        _, after = rest.split(END, 1)
        return before + new_block + after
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + new_block + "\n"


def current_block(text: str) -> str | None:
    if START not in text or END not in text:
        return None
    return START + text.split(START, 1)[1].split(END, 1)[0] + END


def cursor_rule(description: str, body_block: str, existing: str = "") -> str:
    _, body = frontmatter(existing) if existing else ({}, "")
    head = "\n".join(["---", f"description: {json.dumps(one_line(description), ensure_ascii=False)}",
                      "alwaysApply: false", "---", ""])
    return head + replace_block(body, body_block)


def load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def check(repo: Path, entry_root: Path, fix: bool = False) -> dict:
    problems: list[str] = []
    fixed: list[str] = []
    skill_md = SKILL_DIR / "SKILL.md"
    meta, _ = frontmatter(skill_md.read_text(encoding="utf-8"))
    name = meta.get("name", "")
    description = one_line(meta.get("description"))
    version = str((meta.get("metadata") or {}).get("version", ""))

    if not NAME.match(str(name)) or len(str(name)) > 64:
        problems.append("SKILL.md: name must be lowercase letters, digits and single hyphens, up to 64.")
    if name != SKILL_DIR.name:
        problems.append(f"SKILL.md: name {name!r} must match its folder {SKILL_DIR.name!r}.")
    if not description or len(description) > 1024:
        problems.append("SKILL.md: description must have 1 to 1024 characters.")
    if not version:
        problems.append("SKILL.md: metadata.version is missing.")

    try:
        skill_path = SKILL_DIR.relative_to(repo.resolve()).as_posix()
    except ValueError:
        problems.append(f"The skill is not inside the repository {repo}.")
        skill_path = SKILL_DIR.name
    expected = block(name, description, skill_path)

    for rel in ("AGENTS.md", "GEMINI.md"):
        path = entry_root / rel
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if current_block(text) != expected:
            if fix:
                path.write_text(replace_block(text, expected), encoding="utf-8")
                fixed.append(rel)
            else:
                problems.append(f"{rel}: the dome-agent-skill block differs from SKILL.md, so run check_entry_points.py --fix.")

    rule = entry_root / CURSOR_RULE
    text = rule.read_text(encoding="utf-8") if rule.is_file() else ""
    rule_meta, _ = frontmatter(text) if text else ({}, "")
    want = cursor_rule(description, expected, text)
    if text != want:
        if fix:
            rule.parent.mkdir(parents=True, exist_ok=True)
            rule.write_text(want, encoding="utf-8")
            fixed.append(CURSOR_RULE.as_posix())
        else:
            if one_line(rule_meta.get("description")) != description:
                problems.append(f"{CURSOR_RULE.as_posix()}: description differs from SKILL.md.")
            if rule_meta.get("alwaysApply") is not False:
                problems.append(f"{CURSOR_RULE.as_posix()}: alwaysApply must be false, so the rule loads only when it fits.")
            if current_block(text) != expected:
                problems.append(f"{CURSOR_RULE.as_posix()}: the dome-agent-skill block differs from SKILL.md.")
            if not any(p.startswith(CURSOR_RULE.as_posix()) for p in problems):
                problems.append(f"{CURSOR_RULE.as_posix()}: differs from the rule built from SKILL.md, so run --fix.")

    plugin = load(SKILL_DIR / ".claude-plugin" / "plugin.json")
    market = load(entry_root / ".claude-plugin" / "marketplace.json")
    gemini = load(entry_root / "gemini-extension.json")
    if plugin is None:
        problems.append(f"{SKILL_DIR.name}/.claude-plugin/plugin.json is missing or not JSON.")
    if market is None:
        problems.append(".claude-plugin/marketplace.json is missing or not JSON.")
    if gemini is None:
        problems.append("gemini-extension.json is missing or not JSON.")

    short = (plugin or {}).get("description", "")
    if plugin is not None:
        if plugin.get("name") != name:
            problems.append("plugin.json: name differs from SKILL.md.")
        if str(plugin.get("version")) != version:
            problems.append("plugin.json: version differs from SKILL.md metadata.version.")
        if not short:
            problems.append("plugin.json: description is missing.")
    if market is not None:
        entries = [p for p in market.get("plugins") or [] if p.get("name") == name]
        if len(entries) != 1:
            problems.append(f"marketplace.json: needs one plugin entry named {name!r}.")
        else:
            entry = entries[0]
            source = str(entry.get("source", ""))
            if ".." in source or not (repo / source).resolve() == SKILL_DIR:
                problems.append(f"marketplace.json: source must be ./{skill_path}.")
            if str(entry.get("version")) != version:
                problems.append("marketplace.json: version differs from SKILL.md metadata.version.")
            if entry.get("description") != short:
                problems.append("marketplace.json: description differs from plugin.json.")
    if gemini is not None:
        if gemini.get("name") != name:
            problems.append("gemini-extension.json: name differs from SKILL.md.")
        if str(gemini.get("version")) != version:
            problems.append("gemini-extension.json: version differs from SKILL.md metadata.version.")
        if gemini.get("description") != short:
            problems.append("gemini-extension.json: description differs from plugin.json.")
        if gemini.get("contextFileName") != "GEMINI.md":
            problems.append("gemini-extension.json: contextFileName must be GEMINI.md.")

    return {"ok": not problems, "skill": skill_path, "version": version, "problems": problems, "fixed": fixed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the agent entry points agree with SKILL.md.")
    parser.add_argument("--repo", default=str(SKILL_DIR.parent.parent), help="The repository root")
    parser.add_argument("--entry-root", help="Where AGENTS.md and the other entry files are. Default: --repo")
    parser.add_argument("--fix", action="store_true", help="Rewrite the blocks and the Cursor rule from SKILL.md")
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    entry_root = Path(args.entry_root).resolve() if args.entry_root else repo
    result = check(repo, entry_root, args.fix)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
