---
name: dome-agent-skill
description: >
  Use this skill whenever the user wants to assess a supervised machine
  learning paper against the DOME standard (Data, Optimisation, Model,
  Evaluation), generate a DOME Registry entry, or submit a paper to the DOME
  Registry (registry.dome-ml.org). Trigger on requests like "assess this
  paper for DOME compliance", "generate a DOME entry for this DOI/paper",
  "check this paper against DOME", "fill out the DOME schema for this
  publication", "submit this paper to the DOME registry", or when the user
  provides a paper URL/DOI (optionally with a code repository or other
  links) and asks for a DOME report, DOME score, or DOME JSON. Also trigger
  when the user asks how well a paper reports its data/model/evaluation
  practices, or wants reproducibility/FAIR-style feedback grounded in DOME.
license: MIT
metadata:
  version: "0.2.0"
  schema: "DOME schema v1.0.0"
---

# DOME agent skill

This skill drafts a DOME entry for one supervised machine learning paper in biology. It reads the
paper against the [DOME recommendations](https://doi.org/10.1038/s41592-021-01205-4), fills the
21 fields of [DOME schema v1.0.0](https://github.com/BioComputingUP/dome-schema) with evidence for
each answer, writes notes for the person, and after their review can save the entry to DOME
Registry v3 as a draft. The person then checks it and submits it on the website.

It has not been benchmarked. Treat every answer as a draft for a person to check.

`<skill-dir>` below is the folder that holds this file. The scripts do the fetching and checking
and print JSON. You read the paper and write the answers. Install the Python packages once with
`python3 -m pip install -r <skill-dir>/scripts/requirements.txt` (Python 3.10 or later).

Work in a folder for this paper, such as `dome-work/<short-name>/`, unless the person names one.

## The one rule

Only write what the paper, its supplementary files or a checked link says. Do not infer, guess or
fill from memory. When the paper says nothing for a field, write
`Not enough information is available`. A blank field is a correct result. A plausible guess is a
fault.

## Phase 1. Input

Ask for anything missing:

1. The paper's DOI or URL.
2. Any code repository or other link the person knows of. This is optional, since links in the
   paper are found later.

The target is DOME schema v1.0.0, the schema DOME Registry v3 uses. Schema v2.0.0 is no longer
offered. It stays in the older `gavinf97/dome-agent-skill` repository only for earlier work.

If there is no DOI or URL, such as for a preprint that is not posted yet, ask for the PDF and go
on from phase 4.

## Phase 2. Publication details

```bash
python3 <skill-dir>/scripts/resolve_publication.py "<doi-or-url>" --out <work>/publication.json
```

It asks CrossRef, Zenodo, arXiv, bioRxiv, medRxiv and Europe PMC and prints `title`, `authors`,
`journal`, `year`, `doi`, `pmid`, `pmcid` and `source`, the service that answered. Copy these into
`publication` as they are. Do not take them from the PDF. If nothing is found, ask the person for
the details or go on with the PDF alone.

## Phase 3. Full text and supplementary files

```bash
python3 <skill-dir>/scripts/fetch_fulltext.py --outdir <work> --pmcid <pmcid> --doi <doi>
```

With a PMCID it uses the Europe PMC REST API. It also handles arXiv and bioRxiv or medRxiv DOIs.
It keeps supplementary PDF, DOC, DOCX and TXT files up to 20 MB and lists the rest in
`skipped_supplementary` with the reason.

`main_text_format` is `text` when the text is already saved, so phase 4 is not needed for it, or
`pdf` when it needs phase 4. If `needs_manual_upload` is true, ask the person for the PDF.

## Phase 4. Text from PDFs

For a main text in PDF form, a PDF the person gave, and every kept supplementary file:

```bash
python3 <skill-dir>/scripts/extract_pdf_text.py "<file.pdf>" --out "<work>/<name>.txt"
```

It writes the text with a `--- Page N ---` line before each page and prints a JSON summary. A
`warning` means the PDF has no text layer. Say so in the notes. Quote only from these saved texts,
never from a web summary or from memory.

## Phase 5. Fill the 21 fields

Read `references/field_guide_v1.md`. It holds the questions DOME Copilot asks, built from the
same questionnaire, for each field in this order:

- Data: `dataset/provenance`, `dataset/splits`, `dataset/redundancy`, `dataset/availability`
- Optimisation: `optimization/algorithm`, `optimization/meta`, `optimization/encoding`,
  `optimization/parameters`, `optimization/features`, `optimization/fitting`,
  `optimization/regularization`, `optimization/config`
- Model: `model/interpretability`, `model/output`, `model/duration`, `model/availability`
- Evaluation: `evaluation/method`, `evaluation/measure`, `evaluation/comparison`,
  `evaluation/confidence`, `evaluation/availability`

Read the main text first, then the supplementary texts for what is still missing. Write the
answers file `<work>/dome-answers.json`. `references/answers_example_v1.json` shows a whole one:

```json
{
  "schemaVersion": "1.0.0",
  "publication": {"title": "...", "authors": "...", "journal": "...", "year": "2023",
                  "doi": "...", "pmid": "", "pmcid": "", "tags": ["..."], "source": "CrossRef"},
  "answers": {
    "dataset/provenance": {
      "value": "Data Source Name: BioLiP database (version 2023-01).",
      "source": "paper",
      "quote": "exact words copied from the saved text",
      "page": 1,
      "confidence": "high",
      "note": "optional, for the person who checks it"
    },
    "optimization/meta": {
      "value": "Not enough information is available",
      "source": "none",
      "confidence": "medium"
    }
  }
}
```

Every one of the 21 fields must be there. For each answer:

- `value` answers the field's questions in the format the guide gives, in the paper's own terms.
  Write `Not enough information is available` when the paper says nothing.
- `source` is `paper`, `supplementary:<file name>`, `external:<url>` after phase 6, or `none`
  for a field with no information.
- `quote` is the sentence or phrase that supports the answer, copied word for word from the saved
  text, at least a few words long and at most 2,000 characters. Use one passage. If the answer
  needs more than one, put the main one in `quote` and the others in `extra_quotes`. Never join
  passages with an ellipsis.
- `page` is the page of the quote when the text has page marks. `check_quotes.py --write` fills
  it.
- `confidence` is how sure you are that the answer is correct:
  - `high`: the paper states it plainly and the quote shows it.
  - `medium`: the answer joins several passages, comes from supplementary files or a link, or
    covers only part of the questions.
  - `low`: the evidence is indirect, or sources disagree.
  For `Not enough information is available`, it is how sure you are that the paper says nothing.
- `note` is optional. Use it to say what is missing or unclear.

Tags: up to 7 short terms in `publication.tags`, mixing the biology and the machine learning
method, as the guide says. `isAiGenerated` is set to true for you when the entry is built.

Optional typed details, such as data source lists or licences, exist beside the 21 answers in DOME
Registry v3 (`schema/details` in the dome-copilot-local repository). Fill them only if the person
asks. Put them in a `details` list of `{path, key, value, quote, confidence}` and `save_draft.py`
sends them too.

## Phase 6. External check, only for gaps

Only for fields still empty or unclear, and only when the person or the paper gives a code
repository or other link:

```bash
python3 <skill-dir>/scripts/inspect_external_link.py "<url>" > <work>/external-<name>.json
```

For GitHub it reads the repository details and the README, and for other links one capped page.
It never clones or downloads data. Do not browse further. A field filled from it has the source
`external:<url>` and its confidence is at most `medium`, because DOME is about what the paper
itself reports.

## Check the answers

```bash
python3 <skill-dir>/scripts/check_quotes.py <work>/dome-answers.json \
  --text <work>/<main>.txt --text <work>/<supplementary>.txt --text <work>/external-<name>.json --write
python3 <skill-dir>/scripts/validate_entry.py <work>/dome-answers.json --entry-out <work>/dome-entry.json
```

`check_quotes.py` fails for any quote it cannot find in the saved texts. Copy the quote again
from the text, or change the answer to `Not enough information is available`. Never change the
quote to words the text does not hold. `validate_entry.py` checks all 21 fields, the evidence and
the limits of the Registry, then writes the plain v1.0.0 entry and checks it against
`references/dome-schema-v1.0.0.json`. Fix every problem before phase 7.

## Phase 7. Notes

Write `<work>/dome-notes.md`. It is for the person and is never sent to the Registry.

1. Evidence: a table of the 21 fields with source, confidence and page. Name every field that
   came from a link as not reported in the paper itself.
2. Gaps: each field with `Not enough information is available`, and each `low` answer, with one
   line on why.
3. Suggestions: for the main gaps, say how the paper could report better, grounded in the OSAI
   ecosystem. Read `references/osai_guidelines.md`, then run

   ```bash
   python3 <skill-dir>/scripts/suggest_osai_components.py "<gap>" "<gap>" --top 3
   ```

   and name the parts that fit, with their link and OSAI recommendation code. Keep them to this
   paper's gaps.

## Phase 8. Review, then save a draft

Show the person the 21 answers with their quotes and confidence, and the notes. Ask them to
check them. Make the changes they ask for, then run the checks again.

Saving to the Registry is optional. The plain entry `dome-entry.json` is a complete result. To
save, first show the exact requests:

```bash
python3 <skill-dir>/scripts/save_draft.py <work>/dome-answers.json --dry-run
```

Save only after the person says yes to this draft in the current conversation. It needs
`DOME_COPILOT_REGISTRY_URL`, the Registry address, and `DOME_COPILOT_REGISTRY_TOKEN`, a personal
token (`drs_...`) that the person makes on their account page of the Registry and sets in their own
shell. The older names `DOME_REGISTRY_URL` and `DOME_REGISTRY_TOKEN` also work. Never ask them to
paste the token into the conversation. Then:

```bash
python3 <skill-dir>/scripts/save_draft.py <work>/dome-answers.json
```

It creates a draft for the paper and saves each answer with the source `agent_skill`, its quote
and page. It leaves alone any answer a person already wrote or accepted. It never submits, because
a token cannot. Give the person the `link` it prints: there they check and accept each answer, and
send the entry for review.

If it stops with `duplicates`, the Registry already has an entry for this paper. Ask the person
whether to add another (`--allow-duplicate`) or to fill one of their own drafts
(`--entry-id <id>`). If it fails, show the person the `error` it prints. Do not retry with other
settings or call other parts of the API.

## Files

Read these when you need them.

| File | When |
|---|---|
| `references/field_guide_v1.md` | Phase 5, the questions for each field |
| `references/answers_example_v1.json` | Phase 5, a whole answers file for a made-up paper |
| `references/entry_template_v1.json` | The empty shape of a v1.0.0 entry |
| `references/entry_example_v1.json` | The entry built from the example answers |
| `references/dome-schema-v1.0.0.json` | Exact field names and types of schema v1.0.0 |
| `references/osai_guidelines.md` | Phase 7, suggestions from the OSAI ecosystem |
| `docs/agents.md` | Installing the skill in other agents |

## Do not

- invent a publication detail, data size, metric, licence, link or R-code definition;
- quote anything that is not in a text saved by these scripts;
- leave out the source, quote or confidence of an answer;
- clone repositories, download data files or browse beyond phase 6;
- save to the Registry without the person's yes, or try to submit, accept or publish an entry;
- read, print or store the token yourself.
