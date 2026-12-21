# Upstream

Most of the Copilot code here comes from DOME Registry v3 (`gavinf97/dome-registry-v3`, private), so that a fix made there can be carried across, and the other way round.

Lifted from commit `e555901b06b98d26ab4ad401d026820686d4c0d5` on 2 December 2026.

To see what changed upstream since then, run this in a v3 checkout:

```
git diff e555901b06b98d26ab4ad401d026820686d4c0d5 HEAD -- registry-copilot/copilot registry-copilot/tests registry-copilot/vendor schema
```

## Code

| Here | From v3 | Changes |
|---|---|---|
| `src/dome_copilot/core/pdfworker.py` | `registry-copilot/copilot/pdfworker.py` | Wording of one comment. Runs on Windows without `resource`, leaves out a limit that macOS refuses, and `main` takes its arguments so a frozen app can call it |
| `src/dome_copilot/core/pdf.py` | `registry-copilot/copilot/pdf.py` | Starts the reader on Linux, macOS and Windows, and as `--pdf-worker` of a frozen app |
| `src/dome_copilot/core/publication.py` | `registry-copilot/copilot/publication.py` | Adds `mismatch`, which warns when a looked-up DOI or title is not on the first pages of the PDF |
| `src/dome_copilot/core/textutil.py`, `parse.py`, `fields.py`, `licences.py`, `detail_values.py`, `errors.py` | `registry-copilot/copilot/` | In `textutil.py`, `_line_starts` finds the next line in one pass, because a page of many lines took many seconds. v3 does not have this fix yet |
| `src/dome_copilot/core/hostile.py` | `registry-copilot/copilot/hostile.py` | `Guard` refuses the example values of the prompt at any length. `one_text_everywhere` counts a short text from four fields, and never a plain yes or no or a short answer that says the paper gives nothing. A `draft_unusable` message. Not in v3 yet |
| `src/dome_copilot/core/prompts_large.py` | `registry-copilot/copilot/prompts_large.py` | Names the example reason of the review. The words are unchanged. Not in v3 yet |
| `src/dome_copilot/core/prompts/`, `promptfiles.py`, `modes.py`, `versions.py` | the same files in `registry-copilot/copilot/` | None. The prompt files, their versions and the names of the modes must stay the same in both |
| `src/dome_copilot/core/prompts.py` | `registry-copilot/copilot/prompts.py` | Reads the vendored files through `importlib.resources`, and names the example values as `EXAMPLES`. `preprocessing()` as in v3. The words are unchanged |
| `src/dome_copilot/core/details.py` | `registry-copilot/copilot/details.py` | Reads `schema/details` and its lock through `importlib.resources` |
| `src/dome_copilot/core/run.py` | `registry-copilot/copilot/run.py` | The `_index` step and `_title`, as in v3. Imports `providers` from its new place, a `TypeVar` in place of the Python 3.12 generic, logger name, comments, the run time limit comes from the `Job`, `Job.known` gives a `publication_mismatch` warning, a run with no quote found in the paper ends with a `draft_unusable` warning, and a `CutPrompt` is counted before it stops the run |
| `src/dome_copilot/core/mode_large.py` | `registry-copilot/copilot/mode_large.py` | Logger name, and a review reason copied from the example is left out |
| `src/dome_copilot/core/mode_short_context.py`, `prompts_short_context.py`, `retrieve.py` | `registry-copilot/copilot/` of 21 December 2026 (prompt version `short-context@1.0.0`) | Imports and logger name. The run time limit comes from the `Job`. With no embedding model on the provider the passages are found by their words, without a call or a note. The same text in several fields is blanked by the local rule of `hostile.one_text_everywhere`. `prompts_short_context.py` is the same file as in v3 |
| `src/dome_copilot/core/cost.py` | `registry-copilot/copilot/cost.py` | One comment |
| `src/dome_copilot/core/config_file.py`, `models.json` | `registry-copilot/copilot/` | Read through `importlib.resources`. The `default` model is gone |
| `src/dome_copilot/core/logs.py` | `registry-copilot/copilot/logs.py` | Logger names start with `dome_copilot` |
| `src/dome_copilot/providers/caller.py` | `registry-copilot/copilot/providers.py` | No relay, no shared default, no own key flag, no Authorization header without a key, the new address rule, the call time limit comes from the `Caller`, a local address never goes through a proxy, and a reply whose count of prompt tokens is far below what was sent stops the run with `CutPrompt`. Streaming (`Provider.stream`, `_joined`), `json_mode` none and `embed()` with batches of 10 follow the v3 working tree of 18 December 2026; here the embedding model is named by the provider profile, from `embed_model` in `providers.yml`, and not by the `Caller` `KNOWN_PROVIDERS` is gone: `provider_for` reads the profiles from `providers.yml`, whose six v3 hosts keep the v3 values, frozen in `tests/providers/test_catalog.py`, with AI4EOSC on the values of the v3 built-in AI4EOSC model, and it also takes a provider id |
| `src/dome_copilot/providers/address.py` | `registry-copilot/copilot/address.py` | Written again for a local app: https to any host and port, plain http only to this computer and private networks |
| `src/dome_copilot/draft.py` | `registry-copilot/copilot/app.py` (`_job`) and `upload.py` (limits) | New library entry point in place of the HTTP service |
| `src/dome_copilot/entry.py` | none | New |

Not lifted: `app.py`, `upload.py`, `server.py`, `settings.py`, `relay.py`, `address.py`, `__main__.py`. They belong to the Registry service, its shared key, Docker secrets and the relay for typed addresses.

## Written here against v3

These are new, and follow parts of v3 that a fix there may change too.

| Here | Follows in v3 |
|---|---|
| `src/dome_copilot/server/labels.py` | The words of `registry-ui/src/app/core/dome/fields.ts`, copied so the page asks the same questions as the website |
| `src/dome_copilot/server/static/fonts/` | The Lato subsets that v3 serves. `OFL.txt` is the licence file of `google/fonts`, `ofl/lato/OFL.txt` |
| `src/dome_copilot/server/static/` | The DOME colours of `registry-ui/src/styles/_tokens.scss` |
| `src/dome_copilot/registry/client.py` | The token scope of `registry-ws/src/auth/token-scope.ts`, the limits of `registry-ws/src/schema-document/limits.ts` and `entries/dto/inputs.ts`, the token rule of `entries/draft-rules.ts`, and the fill rule of `registry-ui/src/app/core/editor/draft-answers.ts`. One change: a blank answer is not sent |
| `src/dome_copilot/providers/providers.yml` | `registry-ws/src/copilot/presets.ts` for the companies, and `KNOWN_PROVIDERS` of `registry-copilot/copilot/providers.py` for the six hosts with profiles. A new company there belongs here too |
| `src/dome_copilot/server/wiring.py`, `envnames.py`, `providers/catalog.py`, `ollama.py`, `models.py`, `probe.py`, `keys.py`, `mcp/`, `sources/` | None. `sources/` comes from the scripts of the agent skill, which came from `dome-agent-skill` |
| `src/dome_copilot/registry/client.py` `answers_from_entry` | The website sends no quote that the quote check did not find, so a quote whose evidence says `quoteVerified` false is left out here too |

## Files that are not ours

| Here | From v3 | Changes |
|---|---|---|
| `src/dome_copilot/vendor/dome-copilot/` and `dome-copilot.lock.json` | `registry-copilot/vendor/` | None to the IFCA files. Our `NOTICE` names the new place of `prompts.py` |
| `src/dome_copilot/schema/v1.0.0/` | `schema/vendor/v1.0.0/` | None |
| `src/dome_copilot/schema/dome-schema.lock.json` | `schema/dome-schema.lock.json` | None |
| `src/dome_copilot/schema/details/` | `schema/details/` (`CURRENT`, `v0.1.0/details.json`) | None |
| `src/dome_copilot/schema/details.lock.json` | `registry-copilot/copilot/details.lock.json` | None |

## Tests

| Here | From v3 `registry-copilot/tests/` | Changes |
|---|---|---|
| `fake_provider.py`, `make_pdf.py` | same names | The fake no longer answers as the relay |
| `conftest.py` | `conftest.py` and `serve.py` | Runs a draft in this process through `draft.py` in place of starting the HTTP service |
| `test_pdf.py`, `test_text.py`, `test_parse.py`, `test_hostile.py`, `test_logs.py` | same names | Imports and logger names |
| `test_mode_large.py`, `test_publication.py` | same names | A bad request raises `BadRequest` in place of HTTP 400 |
| `test_versions.py`, `test_study_fixes.py` | same names | Imports |
| `test_details.py`, `test_vendor.py` | same names | Paths inside the package. `test_vendor.py` also checks the schema files and that the package finds its files |
| `test_cost.py` | `test_cost.py` | No default model |
| `test_providers.py` | `test_providers.py` | Relay cases dropped. The step down of a weak host is tested by calling it directly. The profiles come from `providers.yml`, and the lifted cases cover the six v3 hosts |
| `test_mode_large.py` | `test_mode_large.py` | Also: the own-key case runs for every fixed host in `providers.yml` |
| `test_address.py`, `test_draft.py`, `test_entry.py`, `test_sources.py`, `test_check_providers.py`, `providers/`, `server/`, `registry/`, `mcp/` | none | New |

Not lifted: `test_relay.py`, `test_service.py`, `test_settings.py`, `serve.py`, `addresses.json`, and the v3 `test_address.py`, because the parts they test are not here.
