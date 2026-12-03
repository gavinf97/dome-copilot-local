# OSAI suggestions for the notes

Use this in phase 7, to suggest how a paper could report better. Point to real parts of the Open
and Sustainable AI (OSAI) ecosystem, such as registries, tools and standards, in place of general
advice.

## Sources

- OSAI guiding principles: [osai.dome-ml.org/guidelines](https://osai.dome-ml.org/guidelines).
  The page is built in JavaScript, so fetch it live or read the paper below when you need the
  exact text of a recommendation. Never write an R-code definition from memory.
- OSAI paper: Attafi et al., "Open and Sustainable AI: challenges, opportunities and the road
  ahead in the life sciences", [arXiv:2505.16619](https://arxiv.org/abs/2505.16619). It sets out
  the OSAI recommendations and maps them to more than 300 parts of the ecosystem.
- OSAI ecosystem list: `suggest_osai_components.py` reads
  [`BioComputingUP/OSAI_ecosystem/data/ecosystem_components_list.yml`](https://github.com/BioComputingUP/OSAI_ecosystem/blob/main/data/ecosystem_components_list.yml)
  live. Each entry has `id`, `name`, `type` (Registry, AI/ML Library, Benchmarking, Code sharing,
  Reproducibility tool, Training and others), `description`, `url`, `access-model`, `domain`,
  `osai-recommendation` (one or more of R1 to R6) and `osai-explanation`.

## How to use it

1. For each field the paper leaves empty or unclear, write the gap in a few plain words, such as
   "model weights or executable not publicly available" or "no dataset licence stated".
2. Pass the gaps to the script:

   ```bash
   python3 <skill-dir>/scripts/suggest_osai_components.py \
     "model weights not publicly available" \
     "no data availability statement" \
     --top 3
   ```

3. For each part it returns that fits, give its `name`, `url`, `type` and OSAI recommendation
   codes, such as "The authors could deposit the trained model on {name} ({url}), in line with OSAI
   {osai_recommendation}."
4. Keep the suggestions to what this paper lacks. A paper with open data and a closed model needs
   suggestions for sharing the model, and none for data repositories.
5. To explain an R-code, fetch `osai.dome-ml.org/guidelines` or the arXiv paper at the time.

## Scope

The suggestions help the authors improve their own reporting, which is the purpose of DOME. They
belong in the notes only and never go into the DOME entry or the Registry draft.
