#!/usr/bin/env python3
"""Suggests parts of the Open and Sustainable AI (OSAI) ecosystem for gaps in a paper's reporting.

Give it short descriptions of the gaps, such as "model weights not publicly available". It reads
the OSAI ecosystem list from BioComputingUP/OSAI_ecosystem (one YAML file of about 150 KB) and
scores each entry by the words it shares with the gap. There is no model, only word matching. The
agent reads the short list and decides what to suggest in the notes.

Carried over from dome-agent-skill.

Usage:
    python3 suggest_osai_components.py "no data availability statement" "model code not released" [--top 3]
    python3 suggest_osai_components.py --local-yml /path/to/ecosystem_components_list.yml "..."

Prints one JSON object on stdout.
"""

import argparse
import json
import sys

import requests
import yaml

DEFAULT_YML_URL = (
    "https://raw.githubusercontent.com/BioComputingUP/OSAI_ecosystem/main/"
    "data/ecosystem_components_list.yml"
)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def load_components(local_yml: str | None) -> list[dict]:
    if local_yml:
        with open(local_yml, "r", encoding="utf-8") as fh:
            raw = fh.read()
    else:
        log(f"Fetching OSAI ecosystem list from {DEFAULT_YML_URL}...")
        resp = requests.get(DEFAULT_YML_URL, timeout=20)
        resp.raise_for_status()
        raw = resp.text
    data = yaml.safe_load(raw) or []
    # The file is a top-level YAML list of component dicts.
    return [c for c in data if isinstance(c, dict) and c.get("id")]


def score_component(component: dict, gap_terms: list[str]) -> int:
    haystack = " ".join(str(component.get(k, "")) for k in
                         ("name", "description", "type", "domain", "osai-explanation")).lower()
    return sum(haystack.count(term.lower()) for term in gap_terms if term)


def suggest_for_gap(components: list[dict], gap: str, top: int) -> list[dict]:
    terms = [t for t in gap.replace("-", " ").split() if len(t) > 3]
    scored = [(score_component(c, terms), c) for c in components]
    scored = [(s, c) for s, c in scored if s > 0]
    scored.sort(key=lambda x: -x[0])
    return [
        {
            "id": c.get("id"), "name": c.get("name"), "type": c.get("type"),
            "description": c.get("description"), "url": c.get("url"),
            "domain": c.get("domain"), "access_model": c.get("access-model"),
            "osai_recommendation": c.get("osai-recommendation"),
            "osai_explanation": c.get("osai-explanation"),
            "match_score": s,
        }
        for s, c in scored[:top]
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Suggest OSAI ecosystem components for DOME reporting gaps.")
    parser.add_argument("gaps", nargs="+", help="One or more short gap descriptions")
    parser.add_argument("--top", type=int, default=3, help="Max suggestions per gap (default 3)")
    parser.add_argument("--local-yml", help="Use a local copy of ecosystem_components_list.yml instead of fetching")
    args = parser.parse_args()

    try:
        components = load_components(args.local_yml)
    except Exception as exc:
        print(json.dumps({"error": f"Could not load OSAI ecosystem list: {exc}"}))
        sys.exit(1)

    log(f"Loaded {len(components)} OSAI ecosystem components.")

    result = {gap: suggest_for_gap(components, gap, args.top) for gap in args.gaps}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
