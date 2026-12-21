# Short context mode

## 1.0.0

21 December 2026. Before, pipeline 3, prompt version ifca-e157c7b/r3.6.

- Each answer is a Markdown list: a bold label for each item, and each data set, model or measure on its own nested bullet, named after itself. The answer comes back as a list of lines.
- "Not enough information is available" goes on the items with nothing to say, not on the whole answer.
- The final check over all 21 answers is off: on a small model it emptied right answers. Its words stay in final-check.jinja.
- Each answer reads the closest passages best first, as many as fit, up to 8, and the search adds a list of usual words for each field (field-words.json). The paper's model name is added to the search only for the questions about the model and its training.
- A blank reply means the provider is busy: Copilot waits 30, 45 and then 60 seconds before it asks again. One field that fails never ends the run; three in a row do, and the drafts so far are kept.
- Near the end of the run's time no new field is asked for, so the drafts so far are sent.

r3.6 had these changes over r3.5, the version before the study of December 2026.
