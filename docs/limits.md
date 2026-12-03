# Limits

What the app can and cannot do, in one place.

## Drafts only

- The app saves drafts to DOME Registry and never sends an entry for review. A token cannot submit, and the Registry refuses it if one tries.
- Answers saved by the app are marked as agent drafts. A person must accept, edit or clear each one on the website before the entry can be sent for review.
- A token cannot change an answer that a person wrote, edited or accepted. The app leaves those answers as they are and lists them.
- A token can read and edit only its owner's drafts.

## Tokens

- A token lasts 1 to 90 days. The account page offers 7, 30, 60 or 90 days.
- Each person can have at most 5 tokens at a time.
- The Registry shows a token only once, when it is made.

## Models

- The model that DOME Registry offers on its own website is not available to this app. Use your own key for a cloud model, or a model on your own computer.
- The paper text goes to the model provider you choose. A model on your own computer keeps it on your computer.
- Small local models may give partial drafts. When the paper does not fit the model, the app says so before the run, trims the text and drafts one section at a time, and marks the result as partial.
- When no answer has a quote that was found in the paper, the run warns that the draft is of no use, and `dome-copilot run` saves the files and exits with code 6. A model that small can only test the connection.
- Every answer is drafted by a model, so a person must check it against the paper.

## Sizes the Registry accepts

| What | Most |
|---|---|
| One answer | 20,000 characters |
| One quote | 2,000 characters, cut at a word by the app |
| Answers in one save | 21, each field once |
| Title | 1,000 characters |
| Tags | 50, each up to 100 characters |
| Change note | 2,000 characters |

The app checks these before it sends anything, so a save that breaks one sends nothing.

## Using the app with no Registry

The app works without a Registry account. At the end of a run, download the DOME JSON file, which follows DOME schema v1.0.0, a PDF report with the quote and page behind each answer, and a table of the answers in a TSV file. Keep the file, share it, or save it as a draft later with `dome-copilot save-draft`.
