---
name: prompts-sync
description: Change a Copilot prompt or setting and keep DOME Copilot Local and DOME Registry v3 in step. Use for "change the prompt", "bump the prompt version", "are the prompts in step", "tag the prompts". Stops before any tag or push.
---

# Prompts in step

The Copilot prompts and settings live in two repositories that must hold the same files:

| Repository | Folder |
|---|---|
| DOME Copilot Local (this one) | `src/dome_copilot/core/prompts` |
| DOME Registry v3 | `registry-copilot/copilot/prompts` |

Each mode (`large`, `small`, `short-context`, `details`) has a `version.json` and a `CHANGELOG.md`. Each version has a tag `prompts-<mode>-<version>` in this repository, such as `prompts-large-1.1.0`. A saved entry records the mode and version that made it, so an out of step prompt shows up there.

DOME Registry v3 is a private repository and holds the check script `scripts/prompts-check.sh`. If you have it, run it after every step. If you do not, the manual check is:

```
diff -rq -x __pycache__ <this repository>/src/dome_copilot/core/prompts <Registry v3>/registry-copilot/copilot/prompts
```

It must print nothing. Then compare the `version` in each mode's `version.json` in the two folders, and check that the tag exists with `git tag --list 'prompts-*'`.

## Steps

1. Run the manual check first. If it fails before you start, stop and say why.
2. Change the file in one repository, on a branch. Read `src/dome_copilot/core/prompts/README.md`, the section "To change a prompt or a setting".
3. Run the version tool and read the new hashes: `python -m dome_copilot.core.versions` here, and `python -m copilot.versions` in `registry-copilot` of the other repository.
4. Choose the new version of each changed mode, MAJOR.MINOR.PATCH:
   - MAJOR when the form of the answers changes.
   - MINOR when a change of words or settings changes what the model does.
   - PATCH for a fix with no effect on the model, such as a typo in a comment.
   A change to a file in `shared/` changes every mode.
5. Write the version and the new hashes in each `version.json`, and add an entry at the top of each `CHANGELOG.md`, in plain sentences.
6. Copy the changed files, the `version.json` files and the changelogs to the other repository, so the two folders are identical. Leave out `__pycache__`.
7. Run the manual check again. It must print nothing, except that the tag of the new version does not exist yet. Run `tests/test_versions.py` through `scripts/heavy.sh`.
8. Commit in both repositories with the same plain sentence, which says what changed and the version. **STOP.** Show the summary and ask before any push or pull request.
9. After both changes are merged to `main`, **STOP** and ask: "Shall I tag `prompts-<mode>-<version>` and push the tag?" Tag only after an explicit yes in this conversation, on the commit that holds the new prompts. Never move or delete a tag that was pushed. A mistake gets a new version.
   ```
   git tag -a prompts-<mode>-<version> -m "Prompts <mode> <version>"
   git push origin prompts-<mode>-<version>
   ```
10. The hosted Copilot and the Registry carry the new version only after the maintainer deploys them. Do not deploy from this skill.

## Measuring a change

A new prompt changes behaviour. Use the `copilot-eval-local` skill to compare it with checked papers before a MINOR or MAJOR version goes out. It costs model calls, so ask first.

## What not to do

- Do not edit the vendored IFCA files or the schema files.
- Do not change one repository and leave the other for later. The tests in both fail until the hashes, the version and the changelog agree.
- Do not tag or push without a yes.
