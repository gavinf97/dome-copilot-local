# Changelog

What changed for people in each version of DOME Copilot Local. The newest is first.

## Unreleased

The first version, not yet released.

- DOME Copilot on your own computer has the same pages as the website: Home, About, How it works, Support and the menu, with the Copilot page at `/use`. Privacy, Your API key and Download say how the copy on your computer handles your paper and keys, and where to get newer versions. The provider list is the website's, with the models on your computer added.
- DOME Copilot no longer offers drafting with DeepSeek or AI4EOSC through DOME Registry. One line points to DOME Registry's own Copilot, at registry.dome-ml.org/copilot. DeepSeek stays a provider you can use with your own key.

- The three ways to draft have plain names: Large model, Small model and Short context, which was called passages mode. Each choice links to how it works, step by step, and the run shows which one it used with the version of its prompts. The command line takes `--mode large`, `small` or `short-context`, and `--pipeline` with the old numbers still works.
- Every word and setting that Copilot sends to a model is in a prompt file in `src/dome_copilot/core/prompts/`, one folder for each mode, with a version and a changelog. A run records its mode and version, such as `large@1.0.0`, and each version is tagged on GitHub, so a draft can always be traced to the words that made it. The How it works page links to the files of each version.
- Answers are Markdown lists, with a bold label for each item and the entries of an item, such as each data set or model, on their own lines. The check step shows them as lists. Copilot no longer copies the brackets of the answer formats. A field leaves only its empty items as "Not enough information is available". Prompt versions 1.0.0 of each mode.
- Short context mode no longer runs a last check over all the answers, since on AI4EOSC it emptied right answers and added notes that said nothing. Each answer now reads the closest passages that fit, best first, and only the questions about the model search with its name.
- A blank reply from the model is taken as a busy provider: Copilot waits and asks again up to three times, and a field or area that still fails leaves the rest of the draft.
- The stricter check that a paper uses machine learning, which turns away reviews and papers that only mention it, is used in large model mode only.
- A server can offer DOME Copilot to many people: with `DOME_COPILOT_PUBLIC_ORIGINS` set, each browser has its own session, keys stay in memory until the session ends, and only models online can be used. The app on your own computer does not change.
- The provider list shows the main providers with their logos, and "More providers" opens the rest. Model names can be picked before a key is added, and OpenRouter, Hugging Face and NVIDIA load their full list without one.
- The page has the same four steps as DOME Registry: paper and model, draft, check, and download or save. The paper and the model are on one page.
- The rest of the page opens once "I understand" is ticked, and the box stays on the page.
- "Edit how Copilot drafts" explains its choices: large model, small model and short context.
- A paper longer than the model takes is read in passages, as DOME Copilot v1 does: each answer comes from the passages closest to its question. Copilot picks this for you when the paper does not fit. AI4EOSC now works with the settings of the DOME Registry built-in AI4EOSC model, with its answers streamed and its embedding model finding the passages.
- A model on another computer of your network asks for your agreement before the paper is sent, as an online provider does.
- The website has a home page, an About section, a download page, a menu and a footer, in the style of DOME Registry. The app on your own computer does not show them.
- The pages, on the website and on your own computer, have the header, cards and buttons of DOME Registry, and the steps to get a token have the LS Login button.
- The website shows the steps as drawings, and the logos of the systems and services it works with. The install steps stand apart for each system, with a button that copies each command.
- Saving to DOME Registry says before it starts what it will do, and afterwards whether the draft was saved. When a session on the website ends, the paper and answers stay on the page, and only the key or token has to be given again.
- On Windows, opening `dome-copilot.exe` from its folder starts the app.
- Find paper still works when Europe PMC is slow or down, because PubMed Central is asked for the text, the licence and the details.
- Draft the 21 DOME answers from a paper with a model you choose, on a page in your browser or from the command line, and export a DOME schema v1.0.0 entry with the quote and page behind each answer.
- Save a draft to DOME Registry v3 with a personal token, then check and submit it on the website.
- Use the DOME agent skill in Claude Code, claude.ai, Codex, Gemini CLI or Cursor, or the same tools over MCP with `dome-copilot mcp`. The Windows, Linux and macOS builds and the Docker image include it.
- Install with Docker, a Windows zip, a Linux `.deb` or a Python wheel.
- The model list comes from `providers.yml`: local servers (Ollama, LM Studio, llama.cpp, vLLM, Jan), the cloud services of DOME Registry v3 and more, and any other OpenAI-compatible address.
- Ollama is called through its own API, so Copilot sets the context size for each paper. A context limit in the model settings keeps it within the memory of your computer.
- Test connection says whether the address answers, whether the key is accepted, how the model gives JSON and how much context it takes.
- When the model says how much context it takes, a paper that leaves little room is drafted one section at a time, and one that does not fit is refused with the size it needs.
- Keys are found in one order: a key typed for the run, then the saved one, then `DOME_COPILOT_KEY_<ID>` in the environment or a `.env` file.
- `dome-copilot providers` lists the providers, their models, and tests one.
- A quote that was not found in the paper is no longer sent to the Registry.
- Plain http cannot reach the internet through a host written as numbers, such as `3627734734`, and link-local addresses are refused.
- The skill's `save_draft.py` treats an answer a person edited as their own, as the app does.
- A quote with an escaped character in the open text of a paper, such as `p &lt; 0.05`, is now found.
- A download from a public service stops at 25 MB or after two minutes in all.
- The paper step shows the licence of a paper it finds, linked to the Creative Commons deed, and says when no open licence was found. For an open access paper with a PDF, a box that is off at first downloads the PDF from PMC and adds it as the paper.
- The PDF reader's process is stopped only while it still runs, so no other program is hit.
- An answer copied from the example in the prompt is left out, and so is a reply that puts one short text, such as a model's name, in four or more fields. Honest answers such as "Not reported." may be in any number of fields.
- A run with no answer whose quote was found in the paper ends with a warning that the draft is of no use, and `dome-copilot run` saves the files and exits with code 6.
- `dome-copilot validate --evidence evidence.json` also says how many fields have an answer and how many of those have a quote found in the paper.
- A run stops with a clear message when the model read far fewer tokens than were sent, as Ollama's OpenAI-compatible address does when it cuts a paper to fit 4,096 tokens.
- `dome-copilot run` fills the title, authors, journal, year and identifiers from a DOI, PMID or PMCID given as the paper, with `--id`, or printed on the first pages of the PDF. `--no-publication` leaves them empty, and a lookup that fails is only a warning.
- `dome-copilot save-draft` makes no second draft for a paper that already has an entry. It lists the entries, `--entry-id` fills your draft, and `--allow-duplicate` makes another.
- An address at Ollama's port 11434 typed without `--provider` uses Ollama's own API, which sets the context for each paper.
- [docs/models.md](docs/models.md) has a table of the models tried so far on one paper, and advice on the size of a local model.
- The last step downloads the report as a PDF in place of Markdown, and a table of the answers as a TSV file. The evidence file is no longer offered there, as it is not part of the DOME entry, and `dome-copilot run --evidence` still saves it.
