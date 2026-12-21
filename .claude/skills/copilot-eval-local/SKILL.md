---
name: copilot-eval-local
description: Compare models, or the app and the agent skill, on the same checked papers, by measuring their drafts against published DOME entries that a person has checked. Use for "evaluate the models", "which model is best", "is the local model good enough", "benchmark the skill", or before changing a suggested model or the prompt. A run on a paid provider costs money, so it stops for approval.
---

# Copilot evaluation, local

A run sends each paper to the chosen provider. A paid provider costs money, and a local model costs time and memory. Do steps 1 to 5, then stop. Continue only after the maintainer answers in the current conversation. An approval covers one run of the listed papers and arms.

## Before the stop

1. Choose the papers. Take published DOME Registry entries that a person filled in or corrected, with an open access PDF and an open licence. Leave out imports that nobody checked and entries drafted by Copilot. Use 10 papers for a first look and 30 for a decision. Mix journals, years and short and long papers. Never use a paper under review.
2. Set aside about a third before you look at any result. Change prompts or settings on the rest. Use the set aside papers once, at the end.
3. Choose the arms: each is a provider, a model, a mode (large or small, or the old pipeline 2 or 1) and, for the skill, the agent that ran it. Run every arm on the same papers in the same week.
4. For paid arms, check prices on the provider's page and compare them with `src/dome_copilot/core/models.json`. Update `checkedOn` if you checked them. A model with no price there has no spending limit, so set none of those arms going without a figure from the price page.
5. Work out the most it can cost: papers x paid arms x `--max-cost-usd` for one paper, at most 0.20 USD. For local arms, say how long one paper took and that the model must already be downloaded. Show the list of papers, the arms, the models, where the data goes and the total. **STOP.** Ask: "This sends <n> papers to <providers> and costs at most <total> USD. Shall I run it?"

## The run

6. Run `scripts/heavy.sh .venv/bin/python -m pytest` first. It uses the fake provider and costs nothing.
7. Run each paper with `dome-copilot run <paper.pdf> --provider <id> --model <name> --key-env <VAR> --max-cost-usd <n> --out <entry> --evidence <evidence> --events <events>`, one paper first. The key stays in the variable and never goes on the command line. Read it, then run the rest one at a time. Local models run one at a time because of memory.
8. Add up `costUsd` from the last `usage` event of each run, and count the whole limit for a run that has none. Stop when the total reaches the agreed amount, when two papers in a row fail, or when the provider asks for credit. Do not raise the limit yourself.
9. Keep results in `reports/`, which git ignores. Do not commit paper text or answers.

## What to report

For each field, over all papers:

| Measure | Meaning |
|---|---|
| Agrees, differs, adds, misses | Judged by a person against the checked entry. Say who judged |
| False answer | The model answered and the paper says nothing. The most harmful fault, so report it first |
| False blank | The standard blank text, and the paper has the answer |
| Quote found | Share of answers whose quote the quote check found in the paper |
| Quote supports | Share of found quotes that a person says support the answer |
| Faults | Blank or broken sections, by error code, and partial drafts from a short context |
| Cost and time | For one paper: middle value and highest |

The checked entry can be wrong. When a draft and the entry differ, read the paper before you call it a fault.

State the prompt version, model ids, provider, context size for local models, date and number of papers. With 10 papers, report counts and no percentages. Say what you did not measure. Until a run like this is done, the README says the agent skill is not benchmarked.

A change to the prompt wrapper needs a new `PROMPT_VERSION` in `core/prompts2.py`. Never edit the vendored IFCA files.
