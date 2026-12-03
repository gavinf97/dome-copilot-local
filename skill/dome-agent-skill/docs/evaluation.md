# Evaluating the skill

The skill has not been benchmarked yet. No figures for its accuracy exist, so none should be
quoted. This page is the plan for a first evaluation, which compares the skill with the DOME
Copilot app on the same 10 papers. The measures are those of the `copilot-eval` skill in DOME
Registry v3 (`.claude/skills/copilot-eval/SKILL.md`), so the two sets of results can be read side
by side.

Model calls cost money and send each paper to the model's provider. Do steps 1 to 4, then stop.
Go on only after the maintainer says yes in the current conversation. A yes covers one run of the
listed papers.

## Before the stop

1. Choose 10 papers. Take published Registry entries that a person filled in or corrected, with
   an open access PDF and an open licence. Leave out imports nobody checked and entries drafted by
   Copilot or by this skill. Mix journals, years, and short and long papers. Never use a paper
   under review. Ten papers give a first look only. A decision needs 30.
2. Name the two arms:
   - Skill: the agent, its version, the model and its settings, and the skill version from
     `SKILL.md`.
   - App: `dome-copilot run` from this repository, with the prompt version and the model. Use the
     same model as the skill where the agent allows it, and say so when it does not.
3. Check the prices on each provider's page on the day, and record the date.
4. Work out the most it can cost: papers x arms x the most one paper may cost. Show the list of
   papers, the arms, the models, where the papers go and the total. **Stop here and ask.**

## The run

5. Run the unpaid tests first: `pytest` for the skill and for the app.
6. Skill arm: start a new agent session for each paper, in an empty work folder. Give only the
   DOI and the words "Assess this paper against DOME with the DOME agent skill". Answer any
   question from the agent with "Use your judgement", and count those questions. Stop at the
   review step of phase 8. Never save a draft to a Registry in an evaluation.
7. The agent must not see the checked entry. Block the Registry website for the session where the
   agent allows it, and read each session's record for visits to it. A run that read the entry is
   left out and reported.
8. App arm: run each paper once with the same PDF the skill used.
9. Run one paper in each arm, read the results, then run the rest. Stop when the agreed total is
   reached, when two papers in a row fail, or when a provider asks for credit. Do not raise the
   limit yourself.
10. Keep results in `reports/`, which git ignores. Do not commit paper text or answers.

## What to measure

For each of the 21 fields, over all papers and for each arm:

| Measure | Meaning |
|---|---|
| Agrees, differs, adds, misses | Judged by a person against the checked entry. Say who judged |
| False answer | An answer where the paper says nothing. The most harmful fault, so report it first |
| False blank | `Not enough information is available` where the paper has the answer |
| Quote found | Skill: quotes that `check_quotes.py` finds in the saved text. App: answers with `quoteVerified` true |
| Quote supports | Found quotes that a person says support the answer |
| Faults | Missing fields, broken files, scripts that failed, and runs the agent did not finish |
| Cost and time | For one paper: the middle value and the highest |

For the skill also report:

- answers by confidence level, and how many of each were judged wrong, to see whether `low` and
  `medium` mark the answers that need most checking;
- answers that came from a link (`external:`), which the paper itself does not report;
- the number of questions the agent asked.

The judge should not know which arm wrote an answer. Give the two sets in a random order with the
arm hidden. The checked entry can be wrong: where an arm and the entry differ, read the paper
before calling it a fault.

## Report

State the date, the 10 papers, the agent and its version, the models, the skill version, the app's
prompt version and who judged. With 10 papers, report counts and no percentages. Say what was not
measured, such as other agents, other models, papers without open access, and run-to-run variation
when each paper ran once. Until a report like this exists, the README and the Registry's agent
skill page say that the skill is not benchmarked.
