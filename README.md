# DOME Copilot Local

DOME Copilot Local drafts a DOME entry from a machine learning paper on your own computer, with a model you choose, such as your own API key or a model that runs on your laptop.

It is at an early stage, so this file will grow as the app does.

## Draft an entry

```
dome-copilot providers list                     # the model services Copilot knows
dome-copilot run paper.pdf supplement.pdf --provider ollama --model qwen3:8b \
  --out entry.json --evidence evidence.json
dome-copilot validate entry.json
```

For a cloud service, set its key first, such as `read -rs DOME_COPILOT_KEY_OPENAI && export DOME_COPILOT_KEY_OPENAI`, and use `--provider openai`. `--base-url` takes any other address. The key is read from the keyring where the page saved it, from `DOME_COPILOT_KEY_<ID>` in the environment or a `.env` file, from `DOME_COPILOT_KEY`, or from the environment variable that `--key-env` names, and never from the command line, so it stays out of your shell history. `docs/models.md` explains each service, and `docs/mcp.md` how to offer Copilot to an AI assistant with `dome-copilot mcp`. Progress goes to the screen as short lines. `dome-copilot run --help` lists every option and the exit codes.

A model on your own computer or network may take 3 hours a run and 30 minutes a call, because it can be slow on a laptop. Set `DOME_COPILOT_RUN_SECONDS` and `DOME_COPILOT_CALL_SECONDS` to change that. Such a model is always called directly, even when a proxy is set.

The drafts are made by a model and a person must check them before they are used.
