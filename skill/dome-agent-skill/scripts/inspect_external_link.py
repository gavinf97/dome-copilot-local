#!/usr/bin/env python3
"""Takes a light look at a code repository or other link that a paper gives.

Use it only for fields still empty after the paper and its supplementary files. For a GitHub
repository it makes one API call for the repository details and reads the README, capped. It never
clones, walks the files or downloads releases or data. For any other link it reads one page,
capped, without HTML tags.

DOME is about what the paper reports, so a field filled from this output has the source
`external:<url>`. Save the output to a file and pass it to check_quotes.py with --text, so its
quotes are checked too.

Carried over from dome-agent-skill.

Usage:
    python3 inspect_external_link.py <url> [--readme-chars 6000] [--page-chars 6000]

Prints one JSON object on stdout.
"""

import argparse
import json
import os
import re
import sys

import requests

GITHUB_RE = re.compile(r"github\.com/([^/\s]+)/([^/\s#?]+)", re.IGNORECASE)
USER_AGENT = "DomeAgentSkill/1.0"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def github_headers() -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def inspect_github(owner: str, repo: str, readme_chars: int) -> dict:
    repo = repo.removesuffix(".git")
    result: dict = {"type": "github", "owner": owner, "repo": repo}

    try:
        r = requests.get(f"https://api.github.com/repos/{owner}/{repo}",
                          headers=github_headers(), timeout=15)
        if r.status_code == 200:
            data = r.json()
            result["metadata"] = {
                "description": data.get("description"),
                "license": (data.get("license") or {}).get("spdx_id"),
                "topics": data.get("topics"),
                "homepage": data.get("homepage"),
                "language": data.get("language"),
                "archived": data.get("archived"),
                "stargazers_count": data.get("stargazers_count"),
                "html_url": data.get("html_url"),
            }
        else:
            result["metadata_error"] = f"GitHub API returned {r.status_code} for repo metadata."
    except Exception as exc:
        result["metadata_error"] = str(exc)

    try:
        r = requests.get(f"https://api.github.com/repos/{owner}/{repo}/readme",
                          headers={**github_headers(), "Accept": "application/vnd.github.raw+json"},
                          timeout=15)
        if r.status_code == 200:
            result["readme_excerpt"] = r.text[:readme_chars]
        else:
            result["readme_error"] = f"GitHub API returned {r.status_code} for README."
    except Exception as exc:
        result["readme_error"] = str(exc)

    return result


def strip_html(html: str) -> str:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def inspect_generic(url: str, page_chars: int) -> dict:
    result: dict = {"type": "generic", "url": url}
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15, stream=True)
        chunk = next(r.iter_content(chunk_size=200_000), b"")
        content_type = r.headers.get("Content-Type", "")
        text = chunk.decode(errors="replace")
        if "html" in content_type.lower():
            text = strip_html(text)
        result["status_code"] = r.status_code
        result["content_type"] = content_type
        result["excerpt"] = text[:page_chars]
    except Exception as exc:
        result["error"] = str(exc)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Lightweight inspection of an external link (GitHub repo or other URL).")
    parser.add_argument("url")
    parser.add_argument("--readme-chars", type=int, default=6000)
    parser.add_argument("--page-chars", type=int, default=6000)
    args = parser.parse_args()

    m = GITHUB_RE.search(args.url)
    if m:
        log(f"Inspecting GitHub repo {m.group(1)}/{m.group(2)} (metadata + README only, no clone)...")
        result = inspect_github(m.group(1), m.group(2), args.readme_chars)
    else:
        log(f"Inspecting generic URL {args.url} (single capped page fetch)...")
        result = inspect_generic(args.url, args.page_chars)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
