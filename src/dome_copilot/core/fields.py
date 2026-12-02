"""The 21 content fields of DOME schema v1.0.0, in display order."""

SECTIONS: dict[str, tuple[str, ...]] = {
    "dataset": ("provenance", "splits", "redundancy", "availability"),
    "optimization": (
        "algorithm",
        "meta",
        "encoding",
        "parameters",
        "features",
        "fitting",
        "regularization",
        "config",
    ),
    "model": ("interpretability", "output", "duration", "availability"),
    "evaluation": ("method", "measure", "comparison", "confidence", "availability"),
}
PATHS: tuple[str, ...] = tuple(f"{s}/{f}" for s, fields in SECTIONS.items() for f in fields)
SECTION_LABELS = {
    "dataset": "Data",
    "optimization": "Optimisation",
    "model": "Model",
    "evaluation": "Evaluation",
}
NULL_TEXT = "Not enough information is available"
