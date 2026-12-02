"""The one file with model ids and prices. Check it against the vendor pages before a change."""

import json

from ..resources import data

MODELS: dict = json.loads(data("core", "models.json").read_text(encoding="utf-8"))
