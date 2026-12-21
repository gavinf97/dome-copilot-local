# Local API

The contract between the page and the local server. `dome-copilot serve` starts the server on `127.0.0.1` and opens the page. Nothing else should call it.

## Who may call it

The server listens on `127.0.0.1`, port 8765. `DOME_COPILOT_HOST` and `DOME_COPILOT_PORT` change them, and Docker sets the host to `0.0.0.0` so that the published port reaches it. When port 8765 is busy and no port was given, a free port takes its place. A port of 0 picks a free port. Whatever the host, the browser reaches the server as `127.0.0.1:<port>` or `localhost:<port>`, so Docker must publish the port under the same number. Every request passes these checks first.

| Check | Rule | When it fails |
|---|---|---|
| `Host` | `127.0.0.1:<port>` or `localhost:<port>` | 403, which stops DNS rebinding |
| `Origin` | When the browser sends one, `http://127.0.0.1:<port>` or `http://localhost:<port>`. `null` is refused | 403 |
| `Sec-Fetch-Site` | On `/api/` calls, when present: `same-origin` or `none` | 403 |
| `X-Dome-Token` | On every `/api/` call, the start-up token. `/health` alone needs none | 401 |

The start-up token is 32 random bytes, made when the server starts. The command line prints and opens `http://127.0.0.1:<port>/use#token=<token>`, the Copilot page. Home, About and Download are around it, as on the website, and need no token, since they hold nothing of yours. An old address with `/#token=` goes on to `/use`. The part after `#` never leaves the browser. The page reads it, keeps it in `sessionStorage` for that tab, removes it from the address bar and sends it in `X-Dome-Token`. A 401 means the page was not opened from that address.

`/`, `/static/...` and `/health` need no token, because they hold only the page. Every response carries a strict `Content-Security-Policy` (`'self'` only, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. API answers and `/` carry `Cache-Control: no-store`.

## Errors

A refused request answers `{ "detail": "<one plain sentence>" }` with its status. The sentence is meant for the person and never holds a key, a token, a provider's reply or paper text.

## Routes

### `GET /health`

Answers 200 `{ "status": "ok" }`. It needs no token, for the Docker health check and the smoke test of the packaged program. The `Host` check still applies.

### `GET /api/info`

```json
{ "version": "0.1.0", "demo": false,
  "limits": { "fileMb": 20, "totalMb": 200, "files": 50 },
  "nullText": "Not enough information is available",
  "sections": [ { "key": "dataset", "letter": "D", "label": "Data", "intro": "...",
                  "fields": [ { "path": "dataset/provenance", "code": "D1", "label": "Data source",
                                "question": "...", "help": "..." } ] } ] }
```

`demo` is true when the server runs with the stand-in services (`dome-copilot serve --demo`), and the page then says that no model is called. The field words are those of DOME Registry v3.

### `GET /api/providers`

```json
{ "providers": [ { "id": "ollama", "label": "Ollama", "adapter": "ollama",
                   "base_url": "http://localhost:11434", "key": "none", "key_url": "",
                   "local": true, "notes": "...", "key_env": "DOME_COPILOT_KEY_OLLAMA" } ] }
```

`adapter` is `openai_compatible`, `anthropic` or `ollama`. `key` is `required`, `optional` or `none`. `key_env` is the environment variable that can hold the key. The list is `src/dome_copilot/providers/providers.yml`, and `docs/models.md` describes each entry. A `base_url` may hold a part to fill in, such as `{resource}`, and the person types the whole address.

The page also gets `main` (shown before "More providers" is opened), `logo` (there is a `/static/logos/<id>.svg`), `models` (names from the provider's documents, to pick from before there is a key) `open_list` (`/api/models` needs no key) and `lists` (false when the provider has no list to load).

### `POST /api/models`

Body `{ "provider": "openai", "baseUrl"?: "...", "key"?: "...", "contextCap"?: 16384 }`. When `key` is left out, the saved key is used, then `DOME_COPILOT_KEY_<ID>` in the environment, then in a `.env` file. `contextCap` counts only for Ollama, and the saved one is used when it is left out. When `baseUrl` is left out, the provider's own address is used. Answers `{ "models": ["..."] }`, which is empty when the provider does not list its models.

### `POST /api/probe`

Body as for `/api/models`, plus `"model"`. Sends one tiny request. Answers:

```json
{ "ok": true, "reachable": true, "keyAccepted": true, "jsonMode": true,
  "contextSize": 128000, "message": "gpt-5.1 answered with a JSON schema." }
```

`keyAccepted`, `jsonMode` and `contextSize` are null when they are not known. `contextSize` is the most the model takes, where the service says it, and no more than `contextCap`. A run of the same model then asks for JSON in the way that worked.

### `GET /api/settings`

```json
{ "provider": "ollama", "model": "qwen3:8b", "baseUrl": "http://127.0.0.1:11434",
  "registryUrl": "https://registry.dome-ml.org", "mode": "large", "noticeSeen": true,
  "contextCap": null, "keysSet": ["openai"], "registryTokenSet": true, "keysRemembered": true }
```

Keys and the Registry token are never returned. `keysSet` names the providers that have a key, and `registryTokenSet` says whether a token is held. `keysRemembered` is true when keys go to the system keyring, and false when they are kept only until the program stops.

### `PUT /api/settings`

Any of `provider`, `model`, `baseUrl`, `registryUrl`, `mode` (`"large"`, `"small"` or `"short-context"`; the old `pipeline` numbers `"2"`, `"1"` and `"3"` are still read), `noticeSeen` (boolean), `contextCap` (a whole number from 4096, or null), plus the write-only `keys` (`{ "<provider id>": "<key>" }`) and `registryToken` (`drs_...`). An empty key or token removes it. Fields left out keep their value. Nothing changes when any field is refused. Answers as `GET`.

Plain settings go to `settings.json` in the settings folder (`$DOME_COPILOT_HOME`, or the platform's own: `%APPDATA%\dome-copilot`, `~/Library/Application Support/dome-copilot`, `$XDG_CONFIG_HOME/dome-copilot`), written with mode 600. Keys go to the system keyring when `keyring` is installed (`pip install 'dome-copilot-local[keyring]'`), and otherwise stay in memory. The environment can supply them too, for Docker: `DOME_COPILOT_KEY_<ID>` for a provider, where `<ID>` is its id in capitals with every character other than a letter or digit made `_` (so `lm-studio` reads `DOME_COPILOT_KEY_LM_STUDIO`), `DOME_COPILOT_REGISTRY_TOKEN` for the token and `DOME_COPILOT_REGISTRY_URL` for the Registry address. A key or address saved on the page comes before the one in the environment.

### `POST /api/resolve`

Body `{ "identifier": "10.1234/abc" }`, which may be a DOI, a PMID or a PMCID. Answers:

```json
{ "id": "k3J...", "publication": { "title": "", "authors": "", "journal": "", "year": "",
  "doi": "", "pmid": "", "pmcid": "" },
  "fullText": true, "characters": 48211, "licence": "CC BY 4.0",
  "licenceUrl": "https://creativecommons.org/licenses/by/4.0/", "openAccess": true,
  "openPdf": true, "source": "Europe PMC" }
```

The open text stays on the server, under `id`, for the last 10 lookups. The page sends `id` back when it starts a run.

`licence` is the name of the paper's licence from Europe PMC, or null when it has none. The version comes from the licence in the paper's open text, and `licenceUrl` is the address of the Creative Commons deed when the version is known. `openAccess` is false when Europe PMC does not list the paper as open access, and null when nobody could be asked. When Europe PMC does not answer within 8 seconds, PubMed Central is asked for the text and the licence instead, and `source` says so. `openPdf` is true when the paper is open access under a Creative Commons licence, has a PMCID and has a PDF.

### `POST /api/paper-pdf`

Body `{ "id": "k3J..." }`, the `id` from `/api/resolve`. Answers with the open PDF of that paper as `application/pdf`, which the page adds as the first file, so it is sent with the run like a PDF the person chose. The server keeps no copy.

The PDF comes from PMC Article Datasets, the copy of the PMC open access set that NCBI keeps in the public `pmc-oa-opendata` bucket on Amazon S3. The JSON file of the latest version of the article must list it as open access under a Creative Commons licence, and the PDF must match the md5 sum given there. When that copy cannot be read, Europe PMC's render link is tried. Only https to `pmc-oa-opendata.s3.amazonaws.com` and `europepmc.org` is asked, and a redirect to any other address is refused. The PDF must start with `%PDF-` and be no larger than 20 MB.

Statuses: 409 when the paper has no open licence or no open PDF, 410 for a lookup that is no longer held, 413 for a PDF over 20 MB, and 502 when the PDF could not be downloaded. Each says what to do, such as adding the PDF by hand.

### `POST /api/runs`

A form, sent as `multipart/form-data`:

| Part | Content |
|---|---|
| `provider`, `model` | Needed |
| `baseUrl` | Optional, the provider's own address when left out |
| `key` | Optional, a key for this run only. When left out, the saved key is used, then the one in the environment |
| `mode` | `large`, `small` or `short-context`, default `large`. The old field `pipeline`, with `2`, `1` or `3`, still works |
| `contextCap` | Optional, for Ollama, the saved one when left out |
| `resolved` | Optional, the `id` from `/api/resolve`. Its details become the publication, and its open text is used when no PDF is sent. A PDF from `/api/paper-pdf` is sent as a `pdf` part like any other |
| `pdf` | None or more. The first is the paper and the rest are supplements |

Limits: each file up to 20 MB, all files up to 200 MB together, at most 50 files, each starting with `%PDF-`. A body larger than the total is refused from its `Content-Length` before it is read. Statuses: 400 for a missing paper, model or key, 409 while another run is going, 410 for a lookup that is no longer held, 411 with no length, 413 over a limit, 415 for a file that is not a PDF.

The answer is `application/x-ndjson`, one event on each line, with the run's id in the `X-Run-Id` header. The events are those of DOME Registry v3, `contracts/copilot-events.md`: `started`, `warning`, `stage`, `gate`, `answer`, `review`, `publication`, `progress`, `usage`, `error` and `done`. The server adds `runId` to `started`, as `registry-ws` does. When a paper was looked up and a PDF was sent too, a `warning` with code `publication_mismatch` says when the looked-up DOI or title is not on the first pages of the PDF. A run that ends normally ends with `done`. A fault ends with an `error` whose `fatal` is true. A cancelled run simply ends, with no `done`. When the page goes away, the run stops.

When the service says how much context the model takes, the server measures the paper before the run. A paper that leaves too little room for all answers at once is drafted one section at a time in the small model mode, and a paper longer than the model takes is read in passages in the short context mode. The run then starts with an `error` whose `fatal` is false and whose `code` is `too_long`, saying so. The short context mode adds the `indexing` stage. The `promptVersion` of `started` names the mode and the version of its prompt files, such as `large@1.0.0`; see `src/dome_copilot/core/prompts/README.md`. A paper that does not fit even in passages is refused with one fatal `error` that says how many tokens it needs.

### `POST /api/runs/cancel`

Body `{ "runId"?: "..." }`. Stops that run, or any run when `runId` is empty. Answers `{ "cancelled": true }`, or false when nothing was running.

### `POST /api/export`

Body:

```json
{ "answers": [ { "path": "dataset/splits", "value": "...", "quote": "..." , "page": 2,
                 "document": 0, "quoteVerified": true, "edited": false } ],
  "publication": { "title": "...", "doi": "..." },
  "run": { "provider": "ollama", "model": "qwen3:8b", "promptVersion": "...",
           "warnings": [], "reviews": [] } }
```

Up to 21 answers, each path once. An edited answer keeps no quote. Answers:

```json
{ "entry": { "x-dome-schema-version": "1.0.0", "publication": {}, "public": false,
             "isAiGenerated": true, "tags": [], "dataset": {}, "optimization": {},
             "model": {}, "evaluation": {} },
  "evidence": { "fields": { "dataset/splits": { "quote": "...", "page": 2, "document": 0,
                                                "quoteVerified": true, "edited": false } } },
  "report": "JVBERi0xLjMK...",
  "table": "section\tfield\tquestion\tanswer\tquote\tpage\tquote found\tedited\n...",
  "files": { "entry": "dome-<doi>.json", "report": "dome-<doi>-report.pdf",
             "table": "dome-<doi>.tsv" } }
```

`entry` fits DOME schema v1.0.0. `report` is the PDF report in base64: the paper, the model, the counts, then each answer with its quote, its page and whether the quote was found or the answer edited, and Copilot's notes. `table` is UTF-8 text with a header and one line for each of the 21 fields, with tabs and line breaks inside a value turned into spaces, and a `'` before a value that starts with `=`, `+`, `-` or `@` so a spreadsheet does not read it as a formula. The page downloads `entry`, `report` and `table`. `evidence` is not offered on the page, as it is not part of the entry, but it stays in the answer, and `dome-copilot run --evidence` and the save to the Registry still use it.

### `POST /api/registry/test`

Body `{ "registryUrl"?: "..." }`, the saved address when left out. Uses the saved token. Answers `{ "ok", "message", "account", "expires", "tokenUrl" }`, where `tokenUrl` is `{registry}/account#tokens`, the part of the account page on which a person makes a token.

### `POST /api/registry/save`

Body as for `/api/export`, plus an optional `registryUrl`. Saves the answers as a draft with the saved `drs_` token, and answers `{ "id", "url", "message" }`. `url` is `{registry}/submit/{id}`, which opens the draft on the website, where the person checks the answers and submits the entry. A token cannot submit. Send the `id` back as `entryId` to save the same run again into the same draft, which a new draft replaces only when the old one is gone. When the Registry made a draft and then refused the answers, the error carries its `id` next to `detail`, so a retry fills that draft instead of making another.

## Services

The server calls the rest of the package only through the `Services` interface in `src/dome_copilot/server/services.py`. `RealServices` in `wiring.py` wires the real modules. `FakeServices` in `fakes.py` stands in for tests and for `dome-copilot serve --demo`.
