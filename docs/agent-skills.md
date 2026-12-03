# Skills for any coding agent

The upkeep tasks of this repository are written as skills in `.claude/skills/<name>/SKILL.md`. Each file is plain Markdown: a short front part with `name` and `description`, then numbered steps. Any agent, or a person, can follow them. A step marked **STOP** names the question to ask before anything that costs money, sends a paper or a key away, or cannot be undone, and the agent waits for a yes from the person.

| Skill | Path | Use for |
|---|---|---|
| add-provider | `.claude/skills/add-provider/SKILL.md` | A provider not yet in the catalogue, or one whose API changed |
| providers-refresh | `.claude/skills/providers-refresh/SKILL.md` | Checking every provider's documents and model list, and the suggested models |
| run-local | `.claude/skills/run-local/SKILL.md` | Starting, checking and stopping the page, Docker or the command line with Ollama |
| release | `.claude/skills/release/SKILL.md` | Preparing a version, up to the tag |
| copilot-eval-local | `.claude/skills/copilot-eval-local/SKILL.md` | Comparing models on the same checked papers |

The DOME agent skill itself, for drafting an entry, is a separate thing in `skill/dome-agent-skill/` and is described in `docs/skill.md`.

## How each agent finds them

- **Claude Code** reads `.claude/skills/` on its own.
- **Codex** reads `AGENTS.md` before it starts, and `AGENTS.md` lists the skills above by path, so Codex opens the right file when a task matches.
- **Gemini CLI** reads `GEMINI.md`, which points to `AGENTS.md`. To have it read `AGENTS.md` directly, add `"context": {"fileName": ["AGENTS.md", "GEMINI.md"]}` to `.gemini/settings.json`.
- **Other agents** that read `AGENTS.md` find the list there. Any other agent can be told: "Follow `.claude/skills/<name>/SKILL.md`."

Codex and Gemini CLI also discover skills by themselves in `.agents/skills/`. This repository does not keep a second copy there, so that there is one file to change. The list in `AGENTS.md` is enough.

Documents, checked on 2 December 2026:

- Codex skills: https://developers.openai.com/codex/skills
- Codex and `AGENTS.md`: https://developers.openai.com/codex/concepts/customization
- Gemini CLI context files: https://geminicli.com/docs/cli/gemini-md/
- Gemini CLI skills: https://geminicli.com/docs/cli/skills/

## Writing a skill

Copy the shape of an existing one. Keep the description to what the skill is for, in the words a person would use (`Use for "..."`), and what it is not for. Write short numbered steps with the exact commands. Put a **STOP** line with the exact question before any paid call, any live call with a key, any download, any tag or push, and anything that writes outside the repository. Follow the writing rules in `AGENTS.md`. Then add the skill to the list in `AGENTS.md` and to the table above.

## The lines for AGENTS.md

```markdown
## Skills

Upkeep tasks are written as skills. Read the file and follow its steps when a task matches. Stop where a step says **STOP** and ask the person.

| Skill | Path | Use for |
|---|---|---|
| add-provider | `.claude/skills/add-provider/SKILL.md` | A provider not yet in the catalogue, or one whose API changed |
| providers-refresh | `.claude/skills/providers-refresh/SKILL.md` | Checking providers' documents and model lists, never with a paid call |
| run-local | `.claude/skills/run-local/SKILL.md` | Starting, checking and stopping the app |
| release | `.claude/skills/release/SKILL.md` | Preparing a version, up to the tag |
| copilot-eval-local | `.claude/skills/copilot-eval-local/SKILL.md` | Comparing models on checked papers, after approval for paid runs |
```
