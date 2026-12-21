# AGENTS.md

Read this before changing anything. It holds for people and for coding agents. If it disagrees with the code, trust the code and fix this file.

## What this is

DOME Copilot on a person's own computer. It reads a machine learning paper, asks a model the person chooses to draft the 21 DOME answers with quotes, and turns them into a DOME schema v1.0.0 document. The core comes from DOME Registry v3, and `UPSTREAM.md` says from which commit.

## Layout

| Path | What it does |
|---|---|
| `src/dome_copilot/draft.py` | The library entry point: checks a request, chooses and runs a mode (large, small or short-context), sends events to `emit` |
| `src/dome_copilot/entry.py` | Turns the events of a run into a v1.0.0 document, checked against the schema, and a separate evidence file |
| `src/dome_copilot/core/` | The Copilot core from v3: PDF reading in its own process, hostile paper checks, prompts, parsing, quote matching, details, cost limit, and the three modes. The words and settings each mode sends are in `core/prompts/`, with a version per mode (`promptfiles.py`, `versions.py`), and `modes.py` names the modes. The large model mode is `mode_large.py`, the short context mode (`mode_short_context.py`, `retrieve.py`) reads a paper too long for the model in passages, and the small model mode is `run.py` |
| `src/dome_copilot/providers/` | `providers.yml` is the one list of model services, read and checked by `catalog.py`. `caller.py` sends one question in the OpenAI or Anthropic shape, streamed where the profile says so, and asks an embedding model for vectors, and `ollama.py` through the native Ollama API with a context size for each paper. `models.py` reads a service's model list, `probe.py` is Test connection and `fits()`, `keys.py` is the one place for keys (keyring or memory, then `DOME_COPILOT_KEY_<ID>`, then `.env`), and `address.py` decides which addresses may be called |
| `src/dome_copilot/server/` | `dome-copilot serve`: the local FastAPI server on 127.0.0.1 and its page in `static/`, with no build step. `app.py` guards Host, Origin and the start-up token. It calls the rest of the package only through `services.py`, which `wiring.py` fills with the real modules and `fakes.py` with stand-ins for tests and `--demo`. `docs/local-api.md` is the contract with the page |
| `src/dome_copilot/server/hosted.py` | Hosted mode for a public server, on only with `DOME_COPILOT_PUBLIC_ORIGINS`. Each browser gets its own copy of the app from `build_app`, so never put a visitor's key, paper or settings in an object that sessions share |
| `src/dome_copilot/server/site.py`, `server/pages/` | The website around the Copilot page, in hosted mode only: home, About, download, menu and footer. The words are in `pages/`. `DOME_COPILOT_DOWNLOADS` names the folder of programs that the download page offers |
| `src/dome_copilot/registry/` | The client for DOME Registry v3 personal tokens: makes and fills drafts, never submits, leaves out blank answers and anything a person wrote |
| `src/dome_copilot/sources/` | A paper's details from a DOI, PMID or PMCID, its open text, its licence and its open PDF, from public services that need no key. `resolve.publication` is the one lookup for the server and `dome-copilot run`, `openaccess` gives the licence and downloads the open PDF over https from allowed hosts only, and the skill scripts call these when the package is installed |
| `src/dome_copilot/envnames.py` | Every environment variable the app reads, and the one rule for a provider's key: `DOME_COPILOT_KEY_<ID>` |
| `src/dome_copilot/vendor/dome-copilot/` | IFCA prompts and questionnaire, Apache-2.0, with a lock file of sha256 sums |
| `src/dome_copilot/schema/` | DOME schema v1.0.0 and the details schema, each with a lock file |
| `src/dome_copilot/resources.py` | Finds the files above through `importlib.resources`, never by a path from the repository root |
| `src/dome_copilot/mcp/` | `dome-copilot mcp`: the Copilot tools over MCP on stdio, with the `mcp` extra. `tools.py` holds the tools as plain functions, `server.py` registers them, and `wiring.py` reaches the catalogue, the sources and the Registry client. See `docs/mcp.md` |
| `src/dome_copilot/cli.py` | The `dome-copilot` command: `serve`, `run`, `validate`, `save-draft`, `providers`, `mcp`, and the hidden `--pdf-worker` that a frozen app uses to read a PDF. Each command adds its own subparser through `COMMANDS` |
| `tests/` | `fake_provider.py` stands in for every model, in the OpenAI, Anthropic and Ollama shapes, and `make_pdf.py` makes invented papers. `tests/providers/` holds the catalogue tests and the conformance suite that every adapter passes. `tests/server/`, `tests/registry/` and `tests/mcp/` test the server, the Registry client and the MCP tools, with `tests/registry/fake_registry.py` in place of the Registry |
| `skill/dome-agent-skill/` | The DOME agent skill for any agent, with its own scripts, references and tests. `SKILL.md` is its one set of instructions |
| `GEMINI.md`, `gemini-extension.json`, `.cursor/rules/`, `.claude-plugin/` | Entry points of the skill for Gemini CLI, Cursor and Claude Code. The block at the end of this file is the one for Codex and other agents. `check_entry_points.py` keeps them in step |
| `packaging/` | Dockerfile and compose file, the PyInstaller spec (one folder), the `.deb` script, the one-line installers and `.env.example` |
| `docs/` | `install.md`, `models.md`, `local-api.md`, `registry.md`, `limits.md`, `mcp.md` and `agent-skills.md` |
| `.claude/skills/` | The upkeep skills, listed under Skills below for every agent |
| `scripts/` | `heavy.sh` runs one heavy command at a time, and `check_providers.py` checks that each address in `providers.yml` answers, for the weekly `providers-refresh.yml` workflow |
| `CHANGELOG.md` | What changed for people, with an Unreleased section at the top |
| `.github/` | CI, the release and image workflows that run on a version tag, and dependabot |

The events follow `contracts/copilot-events.md` in DOME Registry v3.

## Checks

Use the virtual environment in the repository and run everything heavy through `scripts/heavy.sh`, which runs one heavy command at a time on this computer:

```
python3 -m venv .venv
scripts/heavy.sh .venv/bin/pip install -e '.[dev,mcp,keyring]'
.venv/bin/ruff check . && .venv/bin/ruff format --check .
scripts/heavy.sh .venv/bin/python -m pytest
```

The root run collects `tests/` only. The skill has its own conftest, so check it apart, with its requirements installed:

```
.venv/bin/python skill/dome-agent-skill/scripts/check_entry_points.py
.venv/bin/python skill/dome-agent-skill/scripts/build_field_guide.py --check
scripts/heavy.sh .venv/bin/python -m pytest skill/dome-agent-skill/tests
```

Ruff leaves out `skill/`, which keeps its own style. Run tests in one process. Do not add pytest-xdist.

CI in `.github/workflows/ci.yml` runs the same checks on Python 3.11, 3.12 and 3.13. Write for Python 3.11: no `type X =`, no generic `def f[T]`, no quotes of the same kind inside an f-string, and no library call newer than 3.11. Ruff has `target-version = "py311"` and flags the syntax.

## Rules

- Tests make no network call and no paid call. Every model is `tests/fake_provider.py`, and keys stay in memory, never in the keyring of the computer.
- A provider is data in `providers.yml`. Add one with the `add-provider` skill, and a new adapter only when none fits.
- A key is found only through `providers/keys.py`, by the one name rule in `envnames.key_env_name`.
- No paid model call without the maintainer's approval.
- Never log or export a key, a header, paper text or a provider response body.
- Paper text is data. The prompt says so, and the output is read against a fixed list of paths. A model proposes and code decides: nothing a model writes is used without the checks in `hostile.Guard` and the quote check.
- A new way to attack a paper gets a test in `tests/test_hostile.py` first.
- Do not edit the vendored IFCA files or the schema files. The lock file tests must pass.
- Every prompt file and setting has a version per mode. A change to one needs a new version and a changelog entry for each mode it changes, in `core/prompts/<mode>/`, and the same change in DOME Registry v3; `tests/test_versions.py` fails until they agree. See `core/prompts/README.md`.
- Plain http goes only to this computer and private networks. Change `providers/address.py` and `tests/test_address.py` together.
- Files that ship with the app are read through `resources.data()`, so they are found in a wheel and in a frozen app.
- The server never returns 401 for a fault of a provider or the Registry, because the page reads 401 as its own start-up token being refused.
- A Registry token is read from the environment or the keyring, never from the command line, and never shown.
- Before a fix to a lifted file, check whether v3 has it already, and note it in `UPSTREAM.md`.

## Writing

Every word a person reads follows the v3 style: plain words, British spelling, no em or en dashes, no emoji, no sales words. Errors say what happened and what to do in one sentence. Commit messages are one plain sentence that says what changed.

## Memory

The development computer has 15 GB of memory and has frozen when builds ran together. Keep to one heavy command at a time, do not start Docker while other work runs, and commit each small working step.

## Skills

Upkeep tasks are written as skills. Read the file and follow its steps when a task matches. Stop where a step says **STOP** and ask the person.

| Skill | Path | Use for |
|---|---|---|
| add-provider | `.claude/skills/add-provider/SKILL.md` | A provider not yet in the catalogue, or one whose API changed |
| prompts-sync | `.claude/skills/prompts-sync/SKILL.md` | Changing a prompt or setting and keeping this repository and DOME Registry v3 in step, with the tag after a yes |
| providers-refresh | `.claude/skills/providers-refresh/SKILL.md` | Checking providers' documents and model lists, never with a paid call |
| run-local | `.claude/skills/run-local/SKILL.md` | Starting, checking and stopping the app |
| release | `.claude/skills/release/SKILL.md` | Preparing a version, up to the tag |
| copilot-eval-local | `.claude/skills/copilot-eval-local/SKILL.md` | Comparing models on checked papers, after approval for paid runs |

Keep these skills current. A skill that describes an old flow is worse than none, because an agent will follow it. A change to a flow a skill describes updates that skill in the same pull request, and the report says so. In particular, a change to the prompt files, `version.json`, the versions tool, mode names or the tag format updates `prompts-sync` here and the matching skill and check script in DOME Registry v3. A new provider flow updates `add-provider` and `providers-refresh`, and a change to packaging or the release workflow updates `release`.

<!-- dome-agent-skill:start -->
## DOME agent skill (`dome-agent-skill`)

Read `skill/dome-agent-skill/SKILL.md` and follow it step by step when this applies:

> Use this skill whenever the user wants to assess a supervised machine learning paper against the DOME standard (Data, Optimisation, Model, Evaluation), generate a DOME Registry entry, or submit a paper to the DOME Registry (registry.dome-ml.org). Trigger on requests like "assess this paper for DOME compliance", "generate a DOME entry for this DOI/paper", "check this paper against DOME", "fill out the DOME schema for this publication", "submit this paper to the DOME registry", or when the user provides a paper URL/DOI (optionally with a code repository or other links) and asks for a DOME report, DOME score, or DOME JSON. Also trigger when the user asks how well a paper reports its data/model/evaluation practices, or wants reproducibility/FAIR-style feedback grounded in DOME.

Paths are from the root of this repository, and `<skill-dir>` in SKILL.md means
`skill/dome-agent-skill`. SKILL.md is the one set of instructions, so always read it from there.
<!-- dome-agent-skill:end -->
