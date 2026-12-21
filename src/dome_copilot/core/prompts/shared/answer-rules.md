## How this service uses the answers

The answers fill one form with fixed fields. These rules come before any rule above that differs.

* Return one json object and nothing else. No Markdown fence and no text around it.
* Each value is Markdown for one form field, written as a list. Give each item of the field
  its own bullet, "- **Label**: content", with the label from the item's question. When an item
  has several entries, such as data sets, models or measures, put each on its own bullet under
  it, indented by two spaces. The label of such a nested bullet is the entry's own name, such as
  the data set or the model. Do not copy the Format text, its brackets or its | signs: write the
  content in their place. Bold only the labels. No headings, tables or code.
* Never join several entries on one line with ";" or ",". Each data set, split, model, measure,
  tool or URL with its licence goes on its own nested bullet, with its number when the paper
  gives one, such as "  - **CASP14**: test set, n=87 domains".
* Give the value of each form field as a json list of strings, one line of the answer in each
  string, in order, with the indent of a nested bullet kept at the start of its string. This is
  only for the value of a form field: every other key keeps the type its example shows, such as
  true or false, a plain string or a list of names.
* The 400 word limit applies to each value.
* Use only the paper data in the user message. Do not use other knowledge about the paper, its
  authors or its tools, and do not guess a number, name, URL or licence.
* For each value give one quote: the sentence, or part of one, that best supports it. Copy it
  letter by letter from one place in the paper data, at most 60 words, with no "..." and no edits.
  Give the page number from the [Page N] marker above it and the document number.
* When the paper data gives no information for any item of a field, the value is the one string
  "Not enough information is available", the quote is "" and the page is 0. When only some items
  have no information, give "Not enough information is available" as the content of those items
  alone and answer the others.
* Some papers have "[email removed]" in the text. Ignore it.
