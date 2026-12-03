# Changelog

What changed for people in each version of DOME Copilot Local. The newest is first.

## Unreleased

- The model list comes from `providers.yml`: local servers (Ollama, LM Studio, llama.cpp, vLLM, Jan), the cloud services of DOME Registry v3 and more, and any other OpenAI-compatible address.
- Ollama is called through its own API, so Copilot sets the context size for each paper. A context limit in the model settings keeps it within the memory of your computer.
- Test connection says whether the address answers, whether the key is accepted, how the model gives JSON and how much context it takes.
- When the model says how much context it takes, a paper that leaves little room is drafted one section at a time, and one that does not fit is refused with the size it needs.
- Keys are found in one order: a key typed for the run, then the saved one, then `DOME_COPILOT_KEY_<ID>` in the environment or a `.env` file.
- `dome-copilot providers` lists the providers, their models, and tests one.
- `dome-copilot mcp` offers the Copilot tools to an AI assistant over MCP. The Windows, Linux and macOS builds and the Docker image include it.
- A quote that was not found in the paper is no longer sent to the Registry.
