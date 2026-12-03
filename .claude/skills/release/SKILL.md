---
name: release
description: Prepare a release of DOME Copilot Local. Use for "make a release", "tag a version", "bump the version". Stops before the tag. The release workflow then makes a draft release that a person checks and publishes. Not for publishing the release or making the repository public, which the maintainer does.
---

# Release

1. `main` is clean and pushed, and CI is green for that commit. Check it on GitHub with `gh run list --branch main --limit 3`.
2. Run the checks here once more:
   ```
   .venv/bin/ruff check . && .venv/bin/ruff format --check .
   scripts/heavy.sh .venv/bin/python -m pytest
   ```
3. Choose the version: major for a change that breaks the command line, the MCP tools or the exported JSON, minor for new features, patch for fixes. Before 1.0.0, a breaking change is minor.
4. Set the version in `src/dome_copilot/__init__.py`, which `pyproject.toml` reads. Once `CITATION.cff` exists, set its `version` and `date-released` too, so the two match.
5. In `CHANGELOG.md`, turn the Unreleased section into one with the version and date, and start a new empty Unreleased section above it. Write what changed for people, in plain sentences. Name any change to the limits in `docs/limits.md` and any new provider.
6. Commit with "Prepare release X.Y.Z". **STOP.** Ask: "Shall I push this commit to main?" Push only after a yes. Wait for CI to be green on that commit.
7. **STOP.** Ask: "CI is green on <commit>. Shall I tag vX.Y.Z and push the tag? The release workflow will build the wheel, the Windows .exe and the .deb and make a draft release." Tag only after a yes in this conversation:
   ```
   git tag -a vX.Y.Z -m "DOME Copilot Local X.Y.Z"
   git push origin vX.Y.Z
   ```
8. Watch the release workflow with `gh run watch`. When it ends, check the draft release has every file and that the notes match the changelog.
9. Tell the maintainer the draft is ready. A person publishes it on GitHub. Do not publish it, and do not upload to PyPI.

Never move or delete a tag that was pushed. A mistake gets a new patch version.

Release downloads work for other people only once the repository is public, which the maintainer decides.
