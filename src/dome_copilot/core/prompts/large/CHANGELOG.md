# Large model mode

## 1.1.0

21 December 2026.

- Each link, URL, DOI or accession goes on its own line, as its own bullet, never two on one line.

## 1.0.0

21 December 2026. Before, pipeline 2, prompt version ifca-e157c7b/p2.5.

- Each answer is a Markdown list: a bold label for each item, and each data set, model or measure on its own nested bullet, named after itself. The answer comes back as a list of lines.
- "Not enough information is available" goes on the items with nothing to say, not on the whole answer.
- The machine learning check is the stricter one: reviews, protocols and papers that only mention machine learning are turned away.
- A blank reply means the provider is busy: Copilot waits 30, 45 and then 60 seconds before it asks again.
- The full example answer is shown once and a short one for the other fields, which keeps each call smaller.
- Changes from the final check come back as lists of lines too.

p2.5 had these changes over p2.4, the version before the study of December 2026.
