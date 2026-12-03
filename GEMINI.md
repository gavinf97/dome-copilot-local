Read [AGENTS.md](AGENTS.md) first: it holds the rules of this repository and lists the upkeep skills in `.claude/skills/`.

<!-- dome-agent-skill:start -->
## DOME agent skill (`dome-agent-skill`)

Read `skill/dome-agent-skill/SKILL.md` and follow it step by step when this applies:

> Use this skill whenever the user wants to assess a supervised machine learning paper against the DOME standard (Data, Optimisation, Model, Evaluation), generate a DOME Registry entry, or submit a paper to the DOME Registry (registry.dome-ml.org). Trigger on requests like "assess this paper for DOME compliance", "generate a DOME entry for this DOI/paper", "check this paper against DOME", "fill out the DOME schema for this publication", "submit this paper to the DOME registry", or when the user provides a paper URL/DOI (optionally with a code repository or other links) and asks for a DOME report, DOME score, or DOME JSON. Also trigger when the user asks how well a paper reports its data/model/evaluation practices, or wants reproducibility/FAIR-style feedback grounded in DOME.

Paths are from the root of this repository, and `<skill-dir>` in SKILL.md means
`skill/dome-agent-skill`. SKILL.md is the one set of instructions, so always read it from there.
<!-- dome-agent-skill:end -->
