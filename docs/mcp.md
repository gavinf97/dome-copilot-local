# DOME Copilot over MCP

`dome-copilot mcp` offers the Copilot tools to any agent that speaks the Model Context Protocol (MCP), so the agent can draft a DOME entry without the skill files. It runs on your computer and talks to the agent over standard input and output.

The server is built on the official MCP Python SDK, version 2 (`mcp` 2.3.0, checked on 2 December 2026). The Windows, Linux and macOS builds and the Docker image have it already. With Python, install the app with the `mcp` extra:

```
pipx install 'dome-copilot-local[mcp]'
pipx install './dome_copilot_local-<version>-py3-none-any.whl[mcp]'
```

The first line works once the package is on PyPI, and the second with the wheel from a release.

With Docker, the agent starts the image for each session. Pass the settings with `-e`, which takes each value from your environment:

```
docker run -i --rm -e DOME_COPILOT_REGISTRY_URL -e DOME_COPILOT_REGISTRY_TOKEN -e DOME_COPILOT_KEY_OPENAI ghcr.io/gavinf97/dome-copilot-local dome-copilot mcp
```

`read_pdf` then sees only the files inside the container, so add `-v "$HOME/papers:/papers:ro"` and give paths under `/papers`.

## Tools

| Tool | What it does | Sends anything away |
|---|---|---|
| `resolve_publication(identifier)` | Title, authors, journal, year and ids for a DOI, PMID or PMCID | Asks public records such as Europe PMC |
| `fetch_open_text(identifier)` | The open access full text, made safe as a PDF would be | Asks public records |
| `read_pdf(path, document=0)` | The text of a PDF on your computer, with `[Page N]` marks | No |
| `check_quotes(entry_or_answers, text)` | Whether each quote is in the paper text, and on which page | No |
| `validate_entry(entry)` | Whether an entry fits DOME schema v1.0.0 with all 21 fields | No |
| `build_entry(answers, publication, text)` | A v1.0.0 entry and its evidence. A quote counts only if it is found in `text` | No |
| `save_draft(entry, evidence, dry_run=True)` | Saves the entry as a draft in DOME Registry v3 | Only with `dry_run` false |
| `list_providers()` | The model providers in `providers.yml` | No |
| `draft_with_model(pdf_paths, base_url, model, key_env)` | Runs Copilot with a model you choose | The paper goes to that provider and may cost money |

What the tools do on their own:

- Paper text is data. `read_pdf` and `fetch_open_text` leave out hidden text and unseen characters, remove email addresses and report sentences that speak to AI tools. A quote from one of those sentences never counts.
- `save_draft` sends nothing unless `dry_run` is false. Its description tells the agent to show the dry run and wait for your yes. Your client may also ask you before the call, because the tool is marked as one that changes something.
- The Registry token cannot submit. It can make and fill your own drafts, so you check the answers and submit on the Registry website.
- Keys and the token come from environment variables, never from the conversation, and no tool returns them.

## Settings

| Variable | Used by | Holds |
|---|---|---|
| `DOME_COPILOT_REGISTRY_URL` | `save_draft` | The Registry address, such as `https://registry.dome-ml.org` |
| `DOME_COPILOT_REGISTRY_TOKEN` | `save_draft` | A `drs_` token from your account page on the Registry |
| `DOME_COPILOT_KEY_<ID>`, such as `DOME_COPILOT_KEY_OPENAI` | `draft_with_model` | The key for that provider. The agent passes the name, never the key |

The agent skill's older names, `DOME_REGISTRY_URL` and `DOME_REGISTRY_TOKEN`, also work.

A model on your computer, such as Ollama, needs no key. Leave `key_env` empty.

Write a token or key into a config file only when the client cannot read it from your environment. Such a file is then a secret: keep it out of git and readable by you alone.

## Add the server to your agent

In each example, `dome-copilot` must be on the `PATH` that the agent sees. If it is not, give the full path, which `which dome-copilot` prints on Linux and macOS and `where dome-copilot` on Windows.

### Claude Code

```
claude mcp add dome-copilot -- dome-copilot mcp
```

That adds the server for the project you are in. To have it in every project, add `--scope user` before the name:

```
claude mcp add --transport stdio --scope user dome-copilot -- dome-copilot mcp
```

Claude Code starts the server with your shell's environment, so export `DOME_COPILOT_REGISTRY_URL`, `DOME_COPILOT_REGISTRY_TOKEN` and any model key before you start `claude`. To share the server with a project, use `--scope project`, which writes `.mcp.json` in the project folder. Never put a token in that file, because it is meant for git.

Documents: https://code.claude.com/docs/en/mcp

### Claude Desktop

Open Settings, then Developer, then Edit Config, and add:

```json
{
  "mcpServers": {
    "dome-copilot": {
      "command": "/full/path/to/dome-copilot",
      "args": ["mcp"],
      "env": {
        "DOME_COPILOT_REGISTRY_URL": "https://registry.dome-ml.org",
        "DOME_COPILOT_REGISTRY_TOKEN": "drs_..."
      }
    }
  }
}
```

The file is `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows and `~/.config/Claude/claude_desktop_config.json` on Linux. Quit and start Claude Desktop again after a change. Logs are in `mcp-server-dome-copilot.log` in the Claude logs folder.

Documents: https://modelcontextprotocol.io/docs/develop/connect-local-servers

### Codex

```
codex mcp add dome-copilot -- dome-copilot mcp
```

Then let the server see your settings in `~/.codex/config.toml`, without copying their values:

```toml
[mcp_servers.dome-copilot]
command = "dome-copilot"
args = ["mcp"]
env_vars = [
  "DOME_COPILOT_REGISTRY_URL",
  "DOME_COPILOT_REGISTRY_TOKEN",
  "DOME_COPILOT_KEY_OPENAI",
]
tool_timeout_sec = 900
```

`tool_timeout_sec` matters for `draft_with_model`, because a run takes minutes and the default is 60 seconds. A project can have its own `.codex/config.toml`, which Codex reads only for a trusted project.

Documents: https://learn.chatgpt.com/docs/extend/mcp?surface=cli (the old address https://developers.openai.com/codex/mcp leads there)

### Gemini CLI

```
gemini mcp add --scope user dome-copilot dome-copilot mcp
```

Gemini CLI removes variables with `KEY` or `TOKEN` in their names from what the server inherits, so name them in `~/.gemini/settings.json`. `$NAME` reads the value from your environment:

```json
{
  "mcpServers": {
    "dome-copilot": {
      "command": "dome-copilot",
      "args": ["mcp"],
      "env": {
        "DOME_COPILOT_REGISTRY_URL": "$DOME_COPILOT_REGISTRY_URL",
        "DOME_COPILOT_REGISTRY_TOKEN": "$DOME_COPILOT_REGISTRY_TOKEN",
        "DOME_COPILOT_KEY_OPENAI": "$DOME_COPILOT_KEY_OPENAI"
      },
      "timeout": 900000
    }
  }
}
```

Leave `trust` false, so that Gemini CLI asks you before each tool call.

Documents: https://geminicli.com/docs/tools/mcp-server/

### Cursor

Add to `~/.cursor/mcp.json` for every project, or `.cursor/mcp.json` for one:

```json
{
  "mcpServers": {
    "dome-copilot": {
      "type": "stdio",
      "command": "dome-copilot",
      "args": ["mcp"],
      "env": {
        "DOME_COPILOT_REGISTRY_URL": "${env:DOME_COPILOT_REGISTRY_URL}",
        "DOME_COPILOT_REGISTRY_TOKEN": "${env:DOME_COPILOT_REGISTRY_TOKEN}"
      }
    }
  }
}
```

Documents: https://cursor.com/docs/context/mcp. On 2 December 2026 that address led to https://docs.grok.com/build/agents-window/mcp, which describes the same `.cursor/mcp.json` files. Check it again before you rely on it.

## Check it works

Ask the agent to list the tools of `dome-copilot`. All nine should appear. Then ask it to read a PDF with `read_pdf` and give it the full path.

If the server does not start, run `dome-copilot mcp` in a terminal. It waits for input with no output, which is right. Press Ctrl+C to stop it. A message about the `mcp` package means the extra is not installed.

## For developers

The tools are plain functions in `src/dome_copilot/mcp/tools.py`, and `server.py` registers them with the SDK. `wiring.py` holds the few lines that reach the provider catalogue, `dome_copilot.sources` and the Registry client. A dry run of `save_draft` shows `registry.working_payload`, which is what a save sends, as `dome-copilot save-draft --dry-run` does. Tests in `tests/mcp/` call the functions directly and use `tests/fake_provider.py` for every model, so they make no network call.
