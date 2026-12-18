# Saving a draft to DOME Registry

The app can save its answers to DOME Registry as a draft, and you then check them and send the entry for review on the website.

You need an account on the Registry and a token. You can also use the app with no Registry at all, as [limits.md](limits.md#using-the-app-with-no-registry) says.

There are two kinds of DOME Registry, and the app tells them apart by the token:

- The current DOME Registry, at https://registry.dome-ml.org, gives **deposition tokens**, which start with `dome_`.
- DOME Registry v3 gives **personal tokens**, which start with `drs_`.

## Make a deposition token (current DOME Registry)

1. Sign in to https://registry.dome-ml.org with ORCID.
2. Open **Deposition tokens** in the menu under your name, or go to https://registry.dome-ml.org/tokens.
3. Name the token, choose how long it lasts and select **Generate token**.
4. Copy the token straight away, because the Registry shows it only once. It starts with `dome_`.

A deposition token saves each entry once, as a private entry in your account, marked as made with AI. You then check it on the Registry and submit it there to be reviewed and released. The token cannot change, publish or delete anything, so saving the same draft again is refused, and further changes are made on the website. The rest of this page is about personal tokens and DOME Registry v3.

The page shows the steps for the current Registry. To show the steps for DOME Registry v3 instead, for example after the move to v3, set `DOME_COPILOT_REGISTRY_KIND=v3`. Saving works with either kind of token whatever this setting says.

## Make a personal token (DOME Registry v3)

1. Sign in to DOME Registry and open your account page, at `/account` on the Registry address.
2. Under **Personal tokens**, give the new token a name, such as the name of this computer.
3. Choose how long it lasts and select **Create token**.
4. Copy the token straight away, because the Registry shows it only once. It starts with `drs_`.

The account page offers 7, 30, 60 or 90 days, and you can have at most 5 tokens at a time, so remove one before you make another.

## Give the token to the app

In the app, open the settings and paste the Registry address, such as `https://registry.dome-ml.org`, and the token. The app checks the token with one small read before it saves anything.

The address must start with `https://`. Plain `http://` works only for a Registry on your own computer or network, such as a test copy started with Docker.

The app never shows the token in its logs, in error messages or in exported files.

In Docker, or with the command line, set `DOME_COPILOT_REGISTRY_URL` and `DOME_COPILOT_REGISTRY_TOKEN` in the environment instead. What you save on the page comes first. The agent skill reads the same two names, and also `DOME_REGISTRY_URL` and `DOME_REGISTRY_TOKEN` when they are not set, so that an older setup still works.

From the command line, `dome-copilot save-draft entry.json --evidence evidence.json` saves a document that `dome-copilot run` made. Add `--dry-run` to see what would be saved without sending anything, and `--registry URL` to give the address there. The token comes from the environment only.

## What happens when you save

1. The app makes a new draft from the DOI, PMID or PMCID of the paper. The Registry fills in the title, authors and journal from that record. When the Registry finds no record, the app uses the publication details it has.
2. It saves the 21 answers, each with its supporting quote and page, marked as agent drafts.
3. It gives you the link to the draft, which is `/submit/<id>` on the Registry address.
4. On that page you accept, edit or clear each drafted answer, then send the entry for review.

The Registry tells you when the paper already has an entry, and the app shows those entries after the save.

An answer that says "Not enough information is available" is saved as it is, with no quote, the same way the website saves it from DOME Copilot. The Registry counts it as not reported.

A blank answer is not sent. It means that the model gave no answer for that part of the paper, and sending it would clear an earlier draft of the same field. The app lists the blank answers after the save.

## Saving to a draft you already have

When you save to an existing draft, the app fills only the answers that are empty or that still hold an unchecked draft. Answers that a person wrote, edited or accepted stay as they are, and the app lists them so you can compare them on the website.

If someone saves the same draft while the app is saving, the app reads the draft again and tries again, up to twice. If the draft is with the reviewers, take it back on the website first.

## When something goes wrong

| What the app says | What to do |
|---|---|
| The token is wrong or has expired | Make a new token on your account page and paste it in the settings |
| A token can only read and edit your own drafts | Do this step on the website instead |
| No draft with this id | Check the id, and that the entry is yours |
| Saved somewhere else since it was read | Reload the draft and save again |
| The Registry could not use what was sent | Read the reason the app gives, then change the answer it names |
| Too many requests | Wait a minute and try again |
| The Registry could not be reached | Check your connection and the Registry address |

## Remove a token

Remove a token on your account page when you stop using this computer, or at once if someone else may have seen it. The app then stops working with the Registry until you give it a new token.
