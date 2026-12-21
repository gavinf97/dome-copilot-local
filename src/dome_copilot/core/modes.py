"""The ways Copilot drafts, named for the model each suits.

The numbers they had before, pipelines 1, 2 and 3, are still accepted wherever a mode is chosen,
so older settings and requests keep working. They are never shown.
"""

from dataclasses import dataclass

from . import promptfiles


@dataclass(frozen=True)
class Mode:
    id: str
    label: str
    # The pipeline number it had before.
    number: str
    summary: str


LARGE = Mode(
    "large",
    "Large model",
    "2",
    "Reads the whole paper, drafts all 21 answers in one go, then checks them against the paper.",
)
SMALL = Mode(
    "small",
    "Small model",
    "1",
    "Reads the whole paper and drafts one DOME area at a time, with no end check.",
)
SHORT_CONTEXT = Mode(
    "short-context",
    "Short context",
    "3",
    "Reads the closest passages of the paper for each answer, for a model with a small input.",
)
MODES = (LARGE, SMALL, SHORT_CONTEXT)
IDS = tuple(m.id for m in MODES)
# The paper details have their own words and version, after the words of the small model.
DETAILS = "details"
DETAILS_LABEL = "Paper details"

_BY_NAME = {m.id: m for m in MODES} | {m.number: m for m in MODES}


def of(value: object) -> Mode | None:
    """The mode a setting or a request names, by id or by its old number."""
    return _BY_NAME.get(str(value).strip().lower()) if value is not None else None


def version(folder: str) -> str:
    return promptfiles.load(f"{folder}/version.json")["version"]


def prompt_version(folder: str) -> str:
    """What a run records about its words: the mode and the version of its prompt files."""
    return f"{folder}@{version(folder)}"


def described() -> list[dict[str, str]]:
    """Each mode with the version of its prompts, and the paper details last."""
    found = [{"id": m.id, "label": m.label, "version": version(m.id)} for m in MODES]
    return [*found, {"id": DETAILS, "label": DETAILS_LABEL, "version": version(DETAILS)}]
