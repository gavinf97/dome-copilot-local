"""The words the page and the report use for the 21 fields.

Copied from DOME Registry v3, `registry-ui/src/app/core/dome/fields.ts`, so a person reads the same
question here as on the website. Keys keep the schema spelling and labels use British spelling.
"""

from typing import Any

from .services import PATHS, SECTION_LABELS, SECTIONS

LETTERS = {"dataset": "D", "optimization": "O", "model": "M", "evaluation": "E"}
INTROS = {
    "dataset": "The data used to train and test the method",
    "optimization": "How the method was trained and tuned",
    "model": "What the model is and how to get it",
    "evaluation": "How performance was measured",
}

# path: (label, question, help)
FIELDS: dict[str, tuple[str, str, str]] = {
    "dataset/provenance": (
        "Data source",
        "Where did the data come from?",
        "The source and version, number of samples, classes, and any use in earlier work",
    ),
    "dataset/splits": (
        "Data splits",
        "How were the data split?",
        "The sizes of the training, validation and test sets, and any balancing between classes",
    ),
    "dataset/redundancy": (
        "Redundancy",
        "How was redundancy in the data handled?",
        "How similar samples were found and reduced, for example a sequence identity threshold",
    ),
    "dataset/availability": (
        "Data availability",
        "Is the dataset publicly available?",
        "Yes, with a link or how to get access, or no, with the reason",
    ),
    "optimization/algorithm": (
        "Algorithm",
        "Which machine learning algorithm was used?",
        "The algorithm, such as random forest or a convolutional neural network, "
        "with a short description if new",
    ),
    "optimization/meta": (
        "Meta-learning",
        "Was a meta-learning or ensemble strategy used?",
        "Yes, with how the models were combined, or no",
    ),
    "optimization/encoding": (
        "Data encoding",
        "How were the data encoded for the model?",
        "How raw data became numbers, for example one-hot encoding or embeddings",
    ),
    "optimization/parameters": (
        "Parameters",
        "How many parameters does the model have?",
        'The number of learnable parameters, or "Not reported"',
    ),
    "optimization/features": (
        "Input features",
        "Which input features were used?",
        "The type and number of features, and how they were derived or selected",
    ),
    "optimization/fitting": (
        "Fitting",
        "How was overfitting checked?",
        "How training and test performance compare, and whether overfitting was assessed "
        "or ruled out",
    ),
    "optimization/regularization": (
        "Regularisation",
        "Was regularisation used?",
        'The technique and its settings, for example dropout, L2 or early stopping, or "No"',
    ),
    "optimization/config": (
        "Configuration",
        "Are the hyperparameter settings reported?",
        "Yes, with the main hyperparameters and their final values, or no",
    ),
    "model/interpretability": (
        "Interpretability",
        "How interpretable is the model?",
        "Whether it is transparent or a black box, and any method used to explain its predictions",
    ),
    "model/output": (
        "Output",
        "What does the model output?",
        "For example a class, a probability or a score, with units",
    ),
    "model/duration": (
        "Computing time",
        "How much computing time and hardware did it need?",
        'Training or prediction time and the hardware, or "Not reported"',
    ),
    "model/availability": (
        "Model availability",
        "Is the trained model publicly available?",
        "A link to the weights, code or web service, or the reason there is none",
    ),
    "evaluation/method": (
        "Evaluation method",
        "How was the method evaluated?",
        "The cross-validation, independent test set or other validation",
    ),
    "evaluation/measure": (
        "Performance measures",
        "Which performance measures were used?",
        "The measures used, such as AUROC, MCC or F1, and why where it matters",
    ),
    "evaluation/comparison": (
        "Comparison",
        "How does it compare with other methods?",
        "The methods it was compared with and the result",
    ),
    "evaluation/confidence": (
        "Confidence",
        "How certain are the reported results?",
        'Confidence intervals, significance tests or standard deviations, or "Not reported"',
    ),
    "evaluation/availability": (
        "Evaluation availability",
        "Are the evaluation results or code available?",
        "Yes, with a link to the results or the code that reproduces them, or no",
    ),
}

assert set(FIELDS) == set(PATHS), "labels.py must name each of the 21 fields once"  # noqa: S101


def sections() -> list[dict[str, Any]]:
    """The sections and fields in display order, for the page."""
    return [
        {
            "key": key,
            "letter": LETTERS[key],
            "label": SECTION_LABELS[key],
            "intro": INTROS[key],
            "fields": [
                {
                    "path": f"{key}/{name}",
                    "code": f"{LETTERS[key]}{number}",
                    "label": FIELDS[f"{key}/{name}"][0],
                    "question": FIELDS[f"{key}/{name}"][1],
                    "help": FIELDS[f"{key}/{name}"][2],
                }
                for number, name in enumerate(names, start=1)
            ],
        }
        for key, names in SECTIONS.items()
    ]
