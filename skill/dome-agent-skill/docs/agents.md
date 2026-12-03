# Installing the DOME agent skill

The skill is one folder, `skill/dome-agent-skill`, with one set of instructions in `SKILL.md`. It
follows the open [Agent Skills format](https://agentskills.io/specification), so any agent that
reads `SKILL.md` files can use it. Other agents reach the same `SKILL.md` through a short file of
their own, and `scripts/check_entry_points.py` fails in CI when one of those files drifts from it.

Every agent needs Python 3.10 or later and the packages, installed once in the skill folder:

```bash
python3 -m pip install -r skill/dome-agent-skill/scripts/requirements.txt
```

Saving a draft to DOME Registry v3 needs two settings in your own shell. Make the token on your
account page of the Registry, and do not paste it into the agent's chat:

```bash
export DOME_COPILOT_REGISTRY_URL="https://registry.dome-ml.org"   # or the Registry you use
export DOME_COPILOT_REGISTRY_TOKEN="drs_..."
```

These are the names the `dome-copilot` app reads too. The older names `DOME_REGISTRY_URL` and
`DOME_REGISTRY_TOKEN` still work when the new ones are not set.

The repository is private for now, so the commands below that fetch it from GitHub work only for
people with access.

## Claude Code

Inside a Claude Code session:

```
/plugin marketplace add gavinf97/dome-copilot-local
/plugin install dome-agent-skill@dome-marketplace
```

The marketplace file is `.claude-plugin/marketplace.json` at the repository root. Its one plugin
has the source `./skill/dome-agent-skill`, and that folder holds `.claude-plugin/plugin.json` and
`SKILL.md`. A plugin with a single `SKILL.md` at its root loads it as one skill. To use it without
the marketplace, copy or link the folder to `~/.claude/skills/dome-agent-skill`.

## claude.ai

1. Build the zip from the repository root. The skill folder must be the top item in the zip:

   ```bash
   cd skill && zip -r ../dome-agent-skill.zip dome-agent-skill -x 'dome-agent-skill/tests/*' '*/__pycache__/*'
   ```

2. Turn on code execution in Settings > Capabilities.
3. In Customize > Skills, choose "+", then "Create skill" and "Upload a skill", and upload the zip.

This has not been tried on claude.ai yet. If the scripts there cannot reach the web, give the
paper as a PDF. Saving a draft needs the two settings above, so on claude.ai keep the entry file
and the notes, and enter the answers on the Registry website.

## Codex

Codex reads skills from `~/.agents/skills` for you and from `.agents/skills` in a repository, and
it follows links to skill folders. Clone the repository and link the skill:

```bash
git clone https://github.com/gavinf97/dome-copilot-local.git ~/dome-copilot-local
mkdir -p ~/.agents/skills
ln -s ~/dome-copilot-local/skill/dome-agent-skill ~/.agents/skills/dome-agent-skill
```

Restart Codex so it finds the skill. When you start Codex inside the cloned repository, the
`AGENTS.md` at its root also points to the skill.

## Gemini CLI

Install the skill folder for your user:

```bash
gemini skills install https://github.com/gavinf97/dome-copilot-local.git --path skill/dome-agent-skill
```

Add `--scope workspace` to install it for one project only. Gemini CLI also reads skills from
`~/.gemini/skills`, `~/.agents/skills` and the same folders in a project, so a linked folder works
as for Codex.

The repository is also a Gemini CLI extension. `gemini-extension.json` at the root loads
`GEMINI.md`, which points to the skill:

```bash
gemini extensions install https://github.com/gavinf97/dome-copilot-local
```

This copies the whole repository, app included, so the skill install above is lighter. Google
replaced Gemini CLI with Antigravity CLI for unpaid and Google One users on 18 June 2026, and
these steps were not tried on Antigravity CLI.

## Cursor

In the cloned repository, the rule `.cursor/rules/dome-agent-skill.mdc` points the agent to the
skill. Its `description` is the skill's description and `alwaysApply` is false, so the agent
reads it only when a request fits. For other projects, link the skill folder to
`~/.cursor/skills/dome-agent-skill` or `~/.agents/skills/dome-agent-skill`.

The Cursor documents now open on docs.grok.com, under the name Grok Build. They still list
`.cursor/rules`, `.cursor/skills` and `.agents/skills`, and they read `AGENTS.md` too.

## Any other agent

1. Clone the repository and install the packages.
2. Start the agent in the cloned folder, with access to files, Python and the web.
3. Ask it: "Read skill/dome-agent-skill/SKILL.md and follow it for this paper: <DOI>".

## Keeping the entry points in step

After a change to `SKILL.md`, run:

```bash
python3 skill/dome-agent-skill/scripts/check_entry_points.py --fix
python3 skill/dome-agent-skill/scripts/check_entry_points.py
```

`--fix` rewrites the marked block in `AGENTS.md` and `GEMINI.md` and the Cursor rule from
`SKILL.md`. Names, versions and descriptions in `plugin.json`, `marketplace.json` and
`gemini-extension.json` are checked and changed by hand.

## Documents checked

Read on 2 December 2026:

- Agent Skills format: https://agentskills.io/specification
- Claude Code marketplaces: https://code.claude.com/docs/en/plugin-marketplaces
- Claude Code plugin parts, including a single `SKILL.md` at the plugin root:
  https://code.claude.com/docs/en/plugins/components.md
- Skills on claude.ai: https://support.claude.com/en/articles/12512180-use-skills
- Codex skills: https://developers.openai.com/codex/skills, which opens
  https://learn.chatgpt.com/docs/build-skills
- Codex and AGENTS.md: https://developers.openai.com/codex/guides/agents-md, which opens
  https://learn.chatgpt.com/docs/agent-configuration/agents-md
- Gemini CLI extensions: https://geminicli.com/docs/extensions/ and
  https://geminicli.com/docs/extensions/reference/
- Gemini CLI skills: https://geminicli.com/docs/cli/skills/
- Cursor rules: https://cursor.com/docs/context/rules, which opens
  https://docs.grok.com/build/agents-window/rules
- Cursor skills: https://cursor.com/docs/skills.md, which opens
  https://docs.grok.com/build/agents-window/skills.md

None of Codex, Gemini CLI or Cursor is installed on the machine where this was written, so their
steps are checked against these documents only.
