## How this service uses the details

The details fill one form with small typed fields. These rules come before any rule above that
differs. The list, length and null text rules above are for another form and do not apply.

* Return one json object and nothing else. No Markdown fence and no text around it.
* Use only the paper data in the user message. Do not use other knowledge about the paper, its
  authors or its tools. Do not guess, add up, convert or round.
* For each detail give one quote: the sentence, or part of one, that best supports it. Copy it
  letter by letter from one place in the paper data, at most 40 words, with no "..." and no edits.
  Give the page number from the [Page N] marker above it and the document number.
* When the paper does not report a detail, the value is "" or [], the quote is "" and the page is 0.
* yes_no is one of "yes", "no", "not_reported", "not_applicable". Use "yes" or "no" only when the
  paper says so. Use "not_reported" when it does not say, and "not_applicable" only when the
  question cannot apply to this method.
* integer is digits only, in quotation marks, for a number that the paper states. Its quote must
  hold that number.
* text is one short plain sentence or phrase, at most 60 words.
* text_list is a list of short names or phrases, one thing in each.
* url_list is a list of web addresses copied from the paper data. Never complete or repair one.
* licence_list is a list of SPDX ids, such as "CC-BY-4.0", for licences that the paper states with
  their version for this data or software. The licence of the article itself does not count.
* Some papers have "[email removed]" in the text. Ignore it.
