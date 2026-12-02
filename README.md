# DOME Copilot Local

DOME Copilot Local drafts a DOME entry from a machine learning paper on your own computer, with a model you choose, such as your own API key or a model that runs on your laptop.

It is at an early stage, so this file will grow as the app does.

## Draft an entry

```
read -rs DOME_COPILOT_KEY && export DOME_COPILOT_KEY   # type the key; leave out for no key
dome-copilot run paper.pdf supplement.pdf --base-url http://localhost:11434/v1 --model qwen3:8b \
  --out entry.json --evidence evidence.json
dome-copilot validate entry.json
```

The key is read from `DOME_COPILOT_KEY`, or from the environment variable that `--key-env` names, and never from the command line, so it stays out of your shell history. Progress goes to the screen as short lines. `dome-copilot run --help` lists every option and the exit codes.

A model on your own computer or network may take 3 hours a run and 30 minutes a call, because it can be slow on a laptop. Set `DOME_COPILOT_RUN_SECONDS` and `DOME_COPILOT_CALL_SECONDS` to change that. Such a model is always called directly, even when a proxy is set.

The drafts are made by a model and a person must check them before they are used.
