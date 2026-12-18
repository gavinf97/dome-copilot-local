"""The names of the environment variables the app reads, in one place.

A key for a provider is read from `DOME_COPILOT_KEY_<ID>`, where `<ID>` is the provider's id in
capitals with every character other than a letter or a digit made `_`. So `openai` reads
`DOME_COPILOT_KEY_OPENAI` and `lm-studio` reads `DOME_COPILOT_KEY_LM_STUDIO`. Use `key_env_name`
for that rule, both to look a key up and to show the name to a person.
"""

import re

# The key of `dome-copilot run` when --key-env is not given.
KEY = "DOME_COPILOT_KEY"
KEY_PREFIX = "DOME_COPILOT_KEY_"
# The personal Registry token (drs_...) and the address of the Registry website.
REGISTRY_TOKEN = "DOME_COPILOT_REGISTRY_TOKEN"  # noqa: S105 - the name of a variable
REGISTRY_URL = "DOME_COPILOT_REGISTRY_URL"
# Which DOME Registry the page explains how to get a token for: "v1", the current Registry at
# registry.dome-ml.org with deposition tokens (dome_), or "v3" with personal tokens (drs_).
# v1 is the default until the move to v3. Saving works with either token whatever this says.
REGISTRY_KIND = "DOME_COPILOT_REGISTRY_KIND"
# Older names that the agent skill also accepts, so that it still works on its own.
SKILL_REGISTRY_TOKEN = "DOME_REGISTRY_TOKEN"  # noqa: S105 - the name of a variable
SKILL_REGISTRY_URL = "DOME_REGISTRY_URL"
# Where `dome-copilot serve` listens, and where it keeps its settings.
HOST = "DOME_COPILOT_HOST"
PORT = "DOME_COPILOT_PORT"
HOME = "DOME_COPILOT_HOME"
# The https addresses of a copy on the web, which turns hosted mode on. See server/hosted.py
PUBLIC_ORIGINS = "DOME_COPILOT_PUBLIC_ORIGINS"
# The folder with the programs that the download page of such a copy offers.
DOWNLOADS = "DOME_COPILOT_DOWNLOADS"

_NOT_ALNUM = re.compile(r"[^A-Z0-9]")


def key_env_name(provider_id: str) -> str:
    """The environment variable that holds the key for this provider."""
    return KEY_PREFIX + _NOT_ALNUM.sub("_", provider_id.upper())
