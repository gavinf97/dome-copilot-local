# DOME Copilot Local

DOME Copilot Local drafts a DOME entry from a machine learning paper on your own computer. You give it the paper as a PDF or by its DOI, PMID or PMCID, and a model you choose drafts the 21 DOME answers, each with a quote from the paper and its page. You can then download the entry as a DOME schema v1.0.0 file or save it as a draft in DOME Registry.

**Status:** beta. Copilot has not yet been compared with answers written by people for every model, and the agent skill has not been benchmarked. A person must check every draft against the paper before it is used.

## Install

The repository is private for now, so the release files work only for people with access to it.

| Way | Command or step | More |
|---|---|---|
| Docker | From a copy of this repository: `docker compose -f packaging/docker-compose.yml up -d` | [Docker](docs/install.md#docker) |
| Windows | Download `dome-copilot-<version>-windows-x64.zip` from the release, unpack it and run `.\dome-copilot\dome-copilot.exe serve` | [Windows](docs/install.md#windows) |
| Linux (.deb) | `sudo apt install ./dome-copilot-local_<version>_amd64.deb` | [Debian and Ubuntu](docs/install.md#debian-and-ubuntu) |
| pip or pipx | `pipx install './dome_copilot_local-<version>-py3-none-any.whl[mcp,keyring]'` | [Python](docs/install.md#python-with-pipx-or-pip) |

The `mcp` extra adds `dome-copilot mcp` and the `keyring` extra keeps keys in the keyring of your system. The Windows, Linux and macOS builds and the Docker image have both.

The Windows program is not signed, so Windows may warn you the first time. Check each download against `SHA256SUMS` in the release, as [docs/install.md](docs/install.md) shows, or use the one-line installers there, which check it for you.

## Connect a model

| You have | Choose on the page | You give |
|---|---|---|
| A key for a cloud service, such as OpenAI, Anthropic, Google Gemini or Mistral | The service in the list | Your key and a model name |
| A model on your own computer | Ollama, or LM Studio, llama.cpp, vLLM or Jan | A model you have downloaded, because the address is filled in |
| A model server at work or on your network | Other address | Its address, and a key if it asks for one |

The paper text goes only to the model you choose. A model on your own computer keeps it there.

To try a model on your own computer with Ollama:

1. Install Ollama from [ollama.com/download](https://ollama.com/download).
2. Run `ollama pull` with a model your computer can hold. Models of 3B or fewer parameters connect and run, but on the one paper tried so far they wrote no usable answer, so a draft worth checking needs a larger model or a cloud service. See [what was tested](docs/models.md#tested-so-far).
3. Run `dome-copilot serve`, choose Ollama and press Test connection.

[docs/models.md](docs/models.md) lists every service, where to make a key and how much memory a local model needs. Its [Tested so far](docs/models.md#tested-so-far) table gives the time, cost and results of the models tried on one paper.

## Use it

### The page

```
dome-copilot serve
```

This opens the page in your browser at an address on `127.0.0.1`. It takes you through the model, the paper, the run, a check of each answer beside its quote, and the download or save. You can download the DOME JSON file, a PDF report with each answer, its quote and its page, and the same as a table in a TSV file. Add `--demo` to look around with invented answers and no model. Press Ctrl+C in the terminal to stop it.

On the paper step, Find paper looks the paper up by its DOI, PMID or PMCID and shows its licence, such as CC BY 4.0, from Europe PMC. An open access paper is drafted from its open text, so it needs no PDF. When the paper also has an open PDF, you can tick a box to download it from PMC and add it as the paper. The box is off at first. The PDF is kept in memory and sent with the run like a PDF you add yourself, and it is only offered for a paper under a Creative Commons licence.

### The command line

```
dome-copilot run paper.pdf supplement.pdf --provider ollama --model <name> \
  --out entry.json --evidence evidence.json
dome-copilot validate entry.json --evidence evidence.json
```

`dome-copilot providers list` shows the provider ids, `dome-copilot providers models ollama` lists the models of one, and `dome-copilot providers test openai --model <name>` checks a model before a run. For a cloud service, set its key first, such as `read -rs DOME_COPILOT_KEY_OPENAI && export DOME_COPILOT_KEY_OPENAI`, and use `--provider openai`. The key is read from the keyring where the page saved it, from `DOME_COPILOT_KEY_<ID>` in the environment or a `.env` file, from `DOME_COPILOT_KEY`, or from the environment variable that `--key-env` names, and never from the command line, so it stays out of your shell history. Use `--base-url` for an address that is not in the list. Progress goes to the screen as short lines, and `dome-copilot run --help` lists every option and the exit codes.

`dome-copilot run` exits with one of these codes:

| Code | Meaning |
|---|---|
| 0 | Done, and the files are saved |
| 2 | A bad request, such as a file that is not a PDF or a paper too long for the model |
| 3 | The paper uses no machine learning |
| 4 | A fault of the model or the provider |
| 6 | The files are saved, but no answer has a quote that was found in the paper, so look at them and try a larger model |
| 130 | Cancelled |

`dome-copilot validate` with `--evidence` also says how many fields have an answer and how many of those have a quote found in the paper, such as "14 of 21 fields answered, 11 quotes found in the paper". It exits 1 when an entry does not fit DOME schema v1.0.0, and `dome-copilot save-draft` exits 5 when the Registry refused or did not answer.

`run` fills the title, authors, journal, year, DOI, PMID and PMCID of the entry. It looks them up from public services by the DOI, PMID or PMCID that you give with `--id`, or that is printed on the first pages of the paper. You can also give the identifier in place of the PDF, such as `dome-copilot run PMC10716825 --provider deepseek --model deepseek-flash`, and Copilot reads the open full text from Europe PMC. When the lookup fails, the run goes on with what the paper itself shows, and `--no-publication` leaves these fields empty.

A model on your own computer or network may take 3 hours a run and 30 minutes a call, because it can be slow on a laptop. Set `DOME_COPILOT_RUN_SECONDS` and `DOME_COPILOT_CALL_SECONDS` to change that. Such a model is always called directly, even when a proxy is set.

## Save to DOME Registry

1. Make a personal token on your account page of DOME Registry. It starts with `drs_`.
2. Paste the Registry address and the token in the settings of the page, then save.
3. Open the draft on the website, accept, edit or clear each answer, and submit the entry there.

A token can save drafts only. It cannot submit an entry or change an answer that a person wrote. Saving needs a Registry that runs DOME Registry v3, which gives out these tokens.

From the command line, this shows what would be saved and sends nothing. Leave out `--dry-run` to save, with the token in `DOME_COPILOT_REGISTRY_TOKEN`:

```
dome-copilot save-draft entry.json --evidence evidence.json --registry https://registry.dome-ml.org --dry-run
```

See [docs/registry.md](docs/registry.md).

## Use it from an AI agent

- **The DOME agent skill** drafts an entry inside Claude Code, claude.ai, Codex, Gemini CLI or Cursor, with a quote and a confidence level for every answer. See [skill/dome-agent-skill/docs/agents.md](skill/dome-agent-skill/docs/agents.md).
- **The MCP server**, `dome-copilot mcp`, offers the same tools to any agent that speaks the Model Context Protocol, once the app is installed with its `mcp` extra. See [docs/mcp.md](docs/mcp.md).

Upkeep tasks for this repository, such as adding a provider or making a release, are steps in [.claude/skills](.claude/skills) that any agent can follow.

## Limits

- The app saves drafts only and never sends an entry for review. A person accepts, edits or clears each answer on the website.
- A token cannot change an answer that a person wrote, edited or accepted.
- A token lasts 1 to 90 days, and you can have at most 5 at a time.
- The model that DOME Registry offers on its own website is not available to this app.
- The paper text goes to the provider you choose, unless the model runs on your own computer.
- Small local models may give partial drafts. When the paper does not fit the model, the app says so before the run and marks the result as partial.
- Every answer is drafted by a model, so check it against the paper.

All the limits are in [docs/limits.md](docs/limits.md).

## What is in here

| Folder | What it holds |
|---|---|
| `src/dome_copilot` | The app: the Copilot core from DOME Registry v3, the model providers, the local page, the Registry client and the MCP server |
| `skill/dome-agent-skill` | The DOME agent skill, with its scripts, references and tests |
| `docs` | Install, models, limits, Registry, MCP and the local API |
| `packaging` | Docker, the Windows and Linux builds, and the one-line installers |
| `tests` | Tests that use a stand-in for every model and make no network call |
| `.claude/skills` | Upkeep tasks, such as adding a provider or making a release, as steps any agent can follow |
| `.github` | Checks and the release workflows |

To work on the code, start with [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## Cite

If you use DOME Copilot Local, please cite the [DOME Copilot preprint](https://doi.org/10.64898/2026.04.16.718888), together with the [DOME Registry paper](https://doi.org/10.1093/gigascience/giae094) and the DOME recommendations ([Walsh et al. 2021, Nature Methods](https://doi.org/10.1038/s41592-021-01205-4)). [CITATION.cff](CITATION.cff) has the details, and GitHub shows them under "Cite this repository".

## Licence

Everything here is under the [MIT licence](LICENSE), apart from these files, which keep their own licence:

- The prompts and questionnaire in `src/dome_copilot/vendor/dome-copilot/` come from [dome-copilot](https://github.com/IFCA-Advanced-Computing/dome-copilot) by IFCA Advanced Computing under the Apache License 2.0.
- The copy of DOME schema v1.0.0 in `src/dome_copilot/schema/v1.0.0/` comes from [dome-schema](https://github.com/BioComputingUP/dome-schema), which is under CC BY 4.0.
- The Lato font in `src/dome_copilot/server/static/fonts/` is under the SIL Open Font License 1.1.

[NOTICE](NOTICE) says where each one comes from.

## Related

- [DOME Registry](https://registry.dome-ml.org)
- [DOME schema](https://github.com/BioComputingUP/dome-schema)
- [DOME Copilot by IFCA](https://github.com/IFCA-Advanced-Computing/dome-copilot)
- [dome-ml.org](https://dome-ml.org)
