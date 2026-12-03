---
name: run-local
description: Start, check or stop DOME Copilot Local on this computer, as the page, in Docker, or on the command line against Ollama. Use for "run the app", "start it locally", "is it working", "try it with Ollama", or before testing a change by hand. Not for a release build, which is release.
---

# Run locally

This computer is short of memory. Run one of these at a time, and do not start Docker while a build or tests run.

## The page

1. `scripts/heavy.sh .venv/bin/pip install -e '.[dev,mcp,keyring]'` if the code changed since the last install.
2. `.venv/bin/dome-copilot serve`. It listens on 127.0.0.1 only and prints an address with a start-up token. Open that address. A page without the token is refused, which is right.
3. Check: the Model screen lists the providers, and "Test connection" answers for the model you pick. With no model at hand, choose Ollama and check the message says it cannot reach it.
4. Stop with Ctrl+C in the terminal.

## Docker

1. Check `free -g` shows at least 3 GB available.
2. `docker compose -f packaging/docker-compose.yml up -d --build`
3. Wait for `docker compose -f packaging/docker-compose.yml ps` to say healthy, then open the address it prints in the logs: `docker compose -f packaging/docker-compose.yml logs --tail 20`.
4. Ollama on the host is reached from the container at `http://host.docker.internal:11434`: choose Ollama and type that address. See `docs/install.md` if it does not answer.
5. Stop with `docker compose -f packaging/docker-compose.yml down`. Keys in `packaging/.env` stay where they are.

Do not run `docker compose config` or `docker inspect`. They print keys from `packaging/.env`.

## Command line with Ollama

1. `.venv/bin/dome-copilot providers models ollama` lists the models Ollama has. If it does not answer, start Ollama with `ollama serve`.
2. If no model is there, **STOP.** Ask: "Ollama has no model. Shall I download <model>, about <size> GB, to <disk>?" A download uses disk space and memory. Pull it only after a yes.
3. Run one open access paper, made up or with an open licence:
   ```
   .venv/bin/dome-copilot run paper.pdf --provider ollama --model <name> --out entry.json --evidence evidence.json
   ```
4. Check it with `.venv/bin/dome-copilot validate entry.json`, then read a few answers and their quotes in `evidence.json`. A small model may give a partial draft, which the app says. A local model may take up to 3 hours for one paper.
5. Nothing to stop: the command ends by itself. Stop Ollama only if you started it.

Never use a paper under review, and never send a paper to a paid provider from this skill.
