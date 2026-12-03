# Security

Please report a problem privately through GitHub security advisories on this repository. Do not open a public issue.

Include what you did, what you saw and what you expected. Do not include a key, a Registry token, another person's data or the text of a paper that is not open access.

## What the app protects

- **The page is for you alone.** `dome-copilot serve` listens on `127.0.0.1` only, and Docker publishes it on `127.0.0.1` only. The server refuses a request whose `Host` or `Origin` is not its own address.
- **A start-up token guards every call.** The server makes a random token each time it starts and opens the page with it. Another web page or program on your computer cannot use the app without that token.
- **Keys stay out of sight.** A key typed into the page goes to your system keyring when the app is installed with its `keyring` extra, and otherwise stays in memory until the app stops. The app never writes a key or a Registry token to a log, an error or an exported file, and never reads one from the command line.
- **A Registry token can save drafts only.** It can make and fill its owner's drafts. It cannot submit an entry, and it cannot change an answer that a person wrote, edited or accepted.
- **Addresses are limited.** A model address on the internet must use https. Plain http works only for this computer and private networks. The app does not follow a redirect from a model service. The open PDF of a paper is downloaded only over https from PMC's open access copy on Amazon S3 or from Europe PMC, redirects included, and only for a paper under a Creative Commons licence.
- **Paper text is data.** The app reads a PDF in a separate process, removes hidden text, and keeps an answer only when it passes its checks. A quote counts only when it is found in the paper.

The rules behind these are in [AGENTS.md](AGENTS.md), and the checks of the local server are in [docs/local-api.md](docs/local-api.md).
