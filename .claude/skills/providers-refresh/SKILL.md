---
name: providers-refresh
description: Check every provider in the catalogue against its current documents and model list, and update the suggested models with the date checked. Use for "refresh the providers", "are the model suggestions current", "check the provider list", or when the weekly "Provider addresses not answering" issue opens. Never makes a paid call. Not for adding a provider, which is add-provider.
---

# Providers refresh

The catalogue is `src/dome_copilot/providers/providers.yml`. A weekly workflow, `.github/workflows/providers-refresh.yml`, runs `scripts/check_providers.py` and opens one issue when a base URL stops answering. This skill is the fuller check a person or agent runs by hand.

Nothing here sends a key, a paper or a chat request. Reading documents and public model lists is free.

## Steps

1. Run the address check: `python3 scripts/check_providers.py`. Any HTTP reply counts as alive. A failed name lookup, refused connection, certificate fault or timeout is a problem to look into.
2. For each entry that is not local, open its documents on the web and compare them with the entry: base URL, how the key is sent, JSON mode, the name of the output token limit, the model list endpoint. Note anything that changed, with the URL.
3. Read the model list where it needs no key. Where the list needs a key, use the documents' model page. Never call a chat or completion endpoint.
4. Where an entry has `suggested`, check that its model is still current and supports JSON output and a long context, and set its `checked` to today's date. Add `suggested` only for a model the documents name as stable. Leave out previews and models the provider says are retiring. Do the same for the names in `known`, which the page offers before there is a key. When you have checked every entry, set the `checked` date at the top of the file and in `docs/models.md`.
5. For a local entry (Ollama, LM Studio, llama.cpp, vLLM, Jan), check the documents for changes to the default port, the model list endpoint and how the context size is set.
6. If a price changed, update `src/dome_copilot/core/models.json` and its `checkedOn` from the provider's price page. Leave a model out rather than guess its price.
7. A change of protocol, such as a provider dropping OpenAI compatibility, belongs to the `add-provider` skill. Stop and say so.
8. Run the checks:
   ```
   .venv/bin/ruff check . && .venv/bin/ruff format --check .
   scripts/heavy.sh .venv/bin/python -m pytest tests/providers tests/test_check_providers.py
   ```
9. Update `docs/models.md` where a person would see the change. Commit with one plain sentence, such as "Refresh the suggested models of 9 providers". Close the weekly issue if it was open and every address answers again.

Report which entries changed, which addresses did not answer, and which documents could not be read.
