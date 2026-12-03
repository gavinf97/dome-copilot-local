---
name: add-provider
description: Add a model provider that is not yet in the catalogue, or change how the app talks to one whose API has changed. Use for "add a provider", "support <company> models", "<provider> is not in the list", "<provider> dropped OpenAI compatibility". Not for a new model of a listed provider, which the person types or the app reads live, and not for checking listed addresses, which is providers-refresh.
---

# Add a provider

The catalogue is `src/dome_copilot/providers/providers.yml`. Each entry is data: id, label, adapter, base URL, JSON mode, token field, where to get a key, whether it is local, notes. Three adapters read it: `openai` (any OpenAI-compatible API), `anthropic` and `ollama` (the native `/api/chat`, so the context size can be set).

Tests and this skill make no paid call. A live probe needs the person's key and a yes.

## Steps

1. Read the provider's current API documents on the web, not from memory. Note the base URL, how the key is sent, the chat endpoint, how JSON output is asked for (`json_schema`, `json_object` or neither), the name of the output token limit, the model list endpoint, rate limits and prices. Keep the URLs for the notes.
2. Choose the adapter:
   - `openai` when it takes `POST {base}/chat/completions` with `messages` and a Bearer key and returns `choices[0].message.content`. Most do, including local servers such as LM Studio, llama.cpp, vLLM and Jan.
   - `anthropic` when it takes the Messages API: `POST {base}/messages`, `x-api-key`, `anthropic-version`.
   - `ollama` for Ollama itself, so that `num_ctx` can be set.
   - A new adapter only when none fits. See "A new protocol" below.
3. Add the entry to `providers.yml`. Copy the shape of a neighbour, keep ids lower case, and set `json_mode` to what the documents promise, not more. A host that refuses `json_schema` drops a step on its own (`Style` in `providers/caller.py`), but each refusal costs a call. Put the page you read in `docs`, and a model you checked in `suggested` with the date. `tests/providers/test_catalog.py` checks the rules, and `.venv/bin/dome-copilot providers list` shows the result. The key is read from `DOME_COPILOT_KEY_<ID>`, made from the id by `envnames.key_env_name`, so choose an id that reads well there.
4. Run the checks, which use `tests/fake_provider.py` and cost nothing:
   ```
   .venv/bin/ruff check . && .venv/bin/ruff format --check .
   scripts/heavy.sh .venv/bin/python -m pytest tests/providers tests/test_providers.py tests/test_address.py
   ```
   A host on plain http that is not on this computer or a private network is refused by `providers/address.py`. Do not loosen that rule for a provider.
5. **STOP.** Ask: "The tests pass. A live probe sends one tiny request to <provider> with your key from DOME_COPILOT_KEY_<ID>, which may cost a fraction of a cent. Shall I run it?" Run it only after a yes in this conversation, with `.venv/bin/dome-copilot providers test <id> --model <name>`, which is the "Test connection" check of the page (`providers/probe.py`). It reports reachable, key accepted, JSON mode and context size. Never send a paper in a probe. Never print the key.
6. Update `docs/models.md`: one row in the table of services, and the page you read under Sources, with the label, where to get a key, whether it runs locally and anything a person must know, such as a small default context. Prices go in `src/dome_copilot/core/models.json` only when the provider's price page gives them, with `checkedOn`.
7. Commit with one plain sentence, such as "Add <provider> to the model catalogue".

## A new protocol

When a provider has its own API, or a listed one drops OpenAI compatibility:

1. Read how it sends a request and returns text, token counts, a cut-short reply and a refusal.
2. In `src/dome_copilot/providers/caller.py`, add a branch for the new `adapter` value in `_request` (URL, headers, body) and in `_parse` (text, input and cached tokens, output tokens, cut short, refused). `_parse` must not trust the shape of the reply: read each field with a type check, as the existing branches do.
3. Map its error statuses in `_fault` if they differ from the usual 401, 402, 429 and 5xx.
4. Add the adapter name to `ADAPTERS` in `src/dome_copilot/providers/catalog.py` and to `ADAPTER_NAMES` in `src/dome_copilot/server/wiring.py`, and teach `tests/fake_provider.py` the reply shape.
5. Add the adapter to the conformance suite in `tests/providers/`. Every adapter must pass the same cases: a good reply, bad JSON, a refusal, 429 and a reply cut short. Write those tests first.
6. Never log or export a header, a key or a reply body. A fault message is one plain sentence.
7. Then go on from step 4 above.

If the provider changed an address or a field for a model that is already listed, change only the entry and say so in the commit.
