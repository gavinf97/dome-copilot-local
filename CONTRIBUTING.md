# Contributing

Thank you for helping with DOME Copilot Local. Read [AGENTS.md](AGENTS.md) first. It holds the rules for people and for coding agents, and it wins where this page is shorter.

## Report a problem

Open an issue with what you did, what you saw and what you expected. Give the DOI of the paper if it is public, and the provider and model you used. Never paste a key, a Registry token or the text of a paper that is not open access.

Report a security problem privately, as [SECURITY.md](SECURITY.md) says.

## Set up

You need Python 3.11 or newer.

```
git clone https://github.com/gavinf97/dome-copilot-local.git
cd dome-copilot-local
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Add the `keyring` extra to keep keys in your system keyring while you try the page, and the `mcp` extra to work on the MCP server.

## Run the checks

```
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python -m pytest
```

The agent skill has its own tests and checks, with its requirements installed:

```
.venv/bin/pip install -r skill/dome-agent-skill/scripts/requirements.txt
.venv/bin/python skill/dome-agent-skill/scripts/check_entry_points.py
.venv/bin/python skill/dome-agent-skill/scripts/build_field_guide.py --check
.venv/bin/python -m pytest skill/dome-agent-skill/tests
```

CI runs the same checks on Python 3.11, 3.12 and 3.13, so write for Python 3.11.

A change to a prompt or a setting must be made in DOME Registry v3 as well, with a new version and tag. The `prompts-sync` skill in `.claude/skills` has the steps.

Tests make no network call and no paid call. `tests/fake_provider.py` stands in for every model, and `tests/make_pdf.py` makes invented papers. A change that needs a real model call waits for the maintainer to agree to it.

## Add a model provider

Follow the steps in [.claude/skills/add-provider/SKILL.md](.claude/skills/add-provider/SKILL.md). Any agent or person can follow them. In short:

1. Read the provider's own API documents.
2. Add an entry to `src/dome_copilot/providers/providers.yml`, or a new adapter when none of `openai`, `anthropic` and `ollama` fits.
3. Run the provider tests, which cost nothing.
4. Add a row to the table in [docs/models.md](docs/models.md), with the date you read the documents.

A live test with a real key, such as `dome-copilot providers test <id> --model <name>`, comes last, and only with the maintainer's yes.

## Files that are not ours

Do not edit the files in `src/dome_copilot/vendor/dome-copilot/`, which come from [dome-copilot](https://github.com/IFCA-Advanced-Computing/dome-copilot) by IFCA Advanced Computing, or the schema files in `src/dome_copilot/schema/`. Lock files hold their sha256 sums, and the tests fail when one changes. A change to a prompt goes in the wrapper, `src/dome_copilot/core/prompts2.py`, with a new `PROMPT_VERSION`.

Much of `src/dome_copilot/core/` comes from DOME Registry v3. Before you fix a file listed in [UPSTREAM.md](UPSTREAM.md), say so in the pull request, so the fix can be carried across.

## Writing

Every word a person reads follows the same rules as DOME Registry:

- plain words and British spelling, such as licence, organisation and optimisation
- no em or en dashes, no emoji and no exclamation marks
- no sales words, such as seamless, powerful or effortless
- an error says what happened and what to do next, in one sentence
- Copilot drafts answers for people to check, so do not write as if it thinks or knows

A commit message is one plain sentence that says what changed.

## Pull requests

Branch from `main`, keep each pull request to one change, and say in it what you changed and why. Run the checks above first.

## Licence

By contributing you agree that your work is under the [MIT licence](LICENSE) of this repository.
