# Copilot prompt files

These files hold every word that DOME Copilot sends to a model, apart from the IFCA questionnaire and templates it builds on, and the settings that shape each call. Each mode has its own folder with a version and a changelog, so a draft can always be traced to the exact words and settings that made it.

## The modes

| Mode | Folder | Suits | How it reads the paper |
|---|---|---|---|
| Large model | `large/` | Frontier and medium online models, such as DeepSeek, GPT, Claude, Gemini, GLM or Mistral Large | The whole paper. It drafts all 21 answers in one go, then checks them against the paper. A change needs a quote from the paper. |
| Small model | `small/` | Weaker models that can still take a whole paper, such as one on a laptop | The whole paper. It drafts one DOME area at a time, with no end check. |
| Short context | `short-context/` | Models with a small input limit, such as the AI4EOSC model (11,008 tokens) | The passages closest to each question. It writes a short card of the paper's own work, then drafts one answer at a time from the card and the passages. |
| Paper details | `details/` | Any model | The whole paper, one DOME area at a time, as the small model mode. |

`shared/` holds the words and settings that every mode uses. The older names were pipelines: the large model mode was pipeline 2, the small model mode pipeline 1 and the short context mode pipeline 3. The old numbers are still accepted.

## Large model

The usual choice, for online models such as DeepSeek, GPT, Claude, Gemini, GLM or Mistral Large.

1. Copilot reads the text of the paper and its supplements.
2. One call checks that the paper builds or tests a machine learning model, with the stricter check that turns away reviews, protocols and papers that only mention machine learning. The same call copies the title, authors and identifiers when the entry has none.
3. One call drafts all 21 answers from the whole paper, each with a quote. If that call fails, Copilot asks for one DOME area at a time instead.
4. A final check reads all the answers against the paper. It may change an answer, but only with a quote that is found in the paper.
5. Copilot looks for every quote in the paper and marks the ones it cannot find.

Files: `shared/`, `large/`.

## Small model

For weaker models that can still take the whole paper, such as one on a laptop.

1. Copilot reads the text of the paper and its supplements.
2. One call checks that the paper uses machine learning, with the usual IFCA question. A blank or broken reply is asked again, never read as "no".
3. One call for each DOME area, Data, Optimisation, Model and Evaluation, two at a time. Each call holds the whole paper and asks for that area's answers only, so each reply is short.
4. There is no end check. An area that fails leaves the others drafted.
5. Copilot looks for every quote in the paper and marks the ones it cannot find.

Files: `shared/`, `small/`.

## Short context

For models with a small input limit, such as the AI4EOSC model (11,008 tokens).

1. Copilot reads the text of the paper and cuts it into passages of about 4,000 characters.
2. It indexes the passages by meaning, with the provider's embedding model, and by their words. With no embedding model it uses their words alone.
3. One call writes a short card of the paper's own work: what its model does, its data, how it was tested, and the tools it only uses or cites. This call is also the machine learning check.
4. For each of the 21 answers, Copilot finds the passages closest to the question and gives the model as many as fit, best first, up to 8, with the card. Two answers are asked at a time.
5. A blank reply means the provider is busy: Copilot waits 30, 45 and then 60 seconds and asks again. If three answers in a row get no reply, the run stops and keeps the drafts so far.
6. There is no end check. Copilot looks for every quote in the paper and marks the ones it cannot find.

Files: `shared/`, `short-context/`.

## Paper details

The short typed details that a person may ask for after the answers, such as the size of the data or the licence.

1. Copilot reads the whole paper and checks it for machine learning, as the small model mode does.
2. One call for each DOME area asks for its details, each with a quote.
3. Copilot looks for every quote in the paper.

Files: `shared/`, `details/`.

## What each file is

- `.md`: words sent as they are.
- `.jinja`: words with places that the code fills in, written as `{{ name }}`, such as the questions of a field or an example answer.
- `.json`: examples, word lists and settings.
- `settings.json`: the numbers that shape each call, such as token limits, waits after a blank reply, passages for each answer, and whether the stricter machine learning check is on.
- `version.json`: the version of the mode and two hashes, one of its files and one of the prompts the code builds from them.
- `CHANGELOG.md`: what changed in each version.

A mode reads `shared/` and its own folder. The questions themselves come from the IFCA DOME questionnaire (commit e157c7b) in the vendor folder.

## Versions

Each mode has a version, MAJOR.MINOR.PATCH:

- MAJOR when the form of the answers changes, as when answers became lists of lines.
- MINOR when a change of words or settings changes what the model does.
- PATCH for a fix with no effect on the model, such as a typo in a comment.

A change to a file in `shared/` changes every mode. Every run records its mode and version, such as `large@1.0.0`, in its first event, and the Registry keeps it with the entry. Each version is tagged in [DOME Copilot on GitHub](https://github.com/gavinf97/dome-copilot-local) as `prompts-<mode>-<version>`, such as `prompts-large-1.0.0`.

## To change a prompt or a setting

1. Change the file.
2. Run `python -m copilot.versions` in DOME Registry, or `python -m dome_copilot.core.versions` in DOME Copilot, to see the new hashes.
3. Give each changed mode a new version in its `version.json`, with the new hashes, and add an entry at the top of its `CHANGELOG.md`.
4. Make the same change in both repositories. The tests fail until the hashes, the version and the changelog agree.
