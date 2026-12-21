"""Stand-in services for tests and for a demonstration of the page. Nothing here calls a model.

The answers follow `good_answers()` in v3 `registry-copilot/tests/fake_provider.py`: an invented
paper about sorting marbles, with some fields that the paper does not report and one quote that is
not in the paper, so every state on the Check screen can be seen.
"""

import asyncio
import re
from collections.abc import Mapping
from typing import Any

from . import report
from .services import (
    NULL_TEXT,
    PATHS,
    Answer,
    Emit,
    Exported,
    ModelChoice,
    ProbeResult,
    RegistryCheck,
    Resolved,
    RunInfo,
    RunRequest,
    Saved,
    ServiceError,
)

PROMPT_VERSION = "fake-2"

CATALOGUE: list[dict[str, Any]] = [
    {
        "id": "openai",
        "main": True,
        "logo": True,
        "label": "OpenAI",
        "adapter": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "key": "required",
        "key_url": "https://platform.openai.com/api-keys",
        "models": ["gpt-5.1", "gpt-5.1-mini"],
        "local": False,
        "notes": "",
    },
    {
        "id": "anthropic",
        "main": True,
        "logo": True,
        "label": "Anthropic",
        "adapter": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "key": "required",
        "key_url": "https://console.anthropic.com/settings/keys",
        "local": False,
        "notes": "",
    },
    {
        "id": "ollama",
        "main": True,
        "logo": True,
        "label": "Ollama",
        "adapter": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "key": "none",
        "key_url": "",
        "local": True,
        "notes": "Runs on your computer, so the paper stays on it",
    },
    {
        "id": "lmstudio",
        "logo": True,
        "label": "LM Studio",
        "adapter": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
        "key": "none",
        "key_url": "",
        "local": True,
        "notes": "Runs on your computer, so the paper stays on it",
    },
    {
        "id": "custom",
        "label": "Custom address",
        "adapter": "openai_compatible",
        "base_url": "",
        "key": "optional",
        "key_url": "",
        "local": False,
        "notes": "Any OpenAI-compatible address",
    },
]

MODELS = {
    "openai": ["gpt-5.1", "gpt-5.1-mini"],
    "anthropic": ["claude-sonnet-4-5", "claude-haiku-4-5"],
    "ollama": ["qwen3:8b", "llama3.1:8b"],
    "lmstudio": ["qwen3-8b"],
    "custom": [],
}

# path: (value, quote, page, quoteVerified)
ANSWERS: dict[str, tuple[str, str | None, int | None, bool]] = {
    "dataset/provenance": (
        "Total Data Points: N=9999",
        "The data set held 9999 marbles in all.",
        1,
        True,
    ),
    "dataset/splits": (
        "Split Counts: Train: 3000, Test: 1321",
        "into 3000 training and 1321 test marbles, with no marble shared between",
        1,
        True,
    ),
    "dataset/redundancy": (
        "No marble appears in both the training and the test set.",
        "with no marble shared between the two sets",
        1,
        True,
    ),
    "dataset/availability": (
        "The data are public at https://data.example.org/set-7",
        "Data are at data.example.org/set-7",
        2,
        True,
    ),
    "optimization/algorithm": (
        "Random forest classifier.",
        "We trained a random forest of 500 trees",
        1,
        True,
    ),
    "optimization/meta": (NULL_TEXT, None, None, False),
    "optimization/encoding": (
        "Colour and size were scaled to the range 0 to 1.",
        "Colour and size were scaled to the unit range",
        1,
        True,
    ),
    "optimization/parameters": (
        "1,250 parameters.",
        "The model has 1,250 parameters",
        1,
        True,
    ),
    "optimization/features": (
        "Twelve invented features describing each marble.",
        "the twelve features that were invented",
        1,
        True,
    ),
    "optimization/fitting": (
        "Five-fold cross-validation on the training set was used to check overfitting.",
        "We used five-fold cross-validation on the training set",
        2,
        True,
    ),
    "optimization/regularization": (NULL_TEXT, None, None, False),
    "optimization/config": (
        "The number of trees (500) and the maximum depth (12) are reported.",
        "with a maximum depth of twelve",
        2,
        False,
    ),
    "model/interpretability": (
        "Feature importances from the forest are shown for each of the twelve features.",
        "Feature importances are shown in Figure 3",
        3,
        True,
    ),
    "model/output": (
        "A class for each marble: keep or reject.",
        "labels each marble keep or reject",
        1,
        True,
    ),
    "model/duration": (NULL_TEXT, None, None, False),
    "model/availability": (
        "Code is public at https://code.example.org/marbles/sorter under the MIT licence.",
        "The code is at https://code.example.org/marbles/sorter under the MIT licence",
        2,
        True,
    ),
    "evaluation/method": (
        "An independent test set of 1321 marbles.",
        "On the held-out test set of 1321 marbles",
        2,
        True,
    ),
    "evaluation/measure": ("Accuracy and MCC.", "accuracy of 0.91 and an MCC of 0.82", 2, True),
    "evaluation/comparison": (
        "Compared with a logistic regression baseline, which reached an accuracy of 0.84.",
        "a logistic regression baseline reached 0.84",
        3,
        True,
    ),
    "evaluation/confidence": (NULL_TEXT, None, None, False),
    "evaluation/availability": (NULL_TEXT, None, None, False),
}
assert set(ANSWERS) == set(PATHS)  # noqa: S101

PAPER = {
    "title": "Sorting marbles with a random forest",
    "authors": "Doe, J; Roe, R",
    "journal": "Journal of Invented Results",
    "year": "2025",
    "doi": "10.1234/marbles.2025.7",
    "pmid": "40000001",
    "pmcid": "PMC9000001",
}


def small_pdf(
    lines: tuple[str, ...] = (PAPER["title"], "An invented paper for the demo."),
) -> bytes:
    """A one page PDF with a few lines of text, made here so the demo needs no file."""
    text = " ".join(f"({line}) Tj T*" for line in lines)
    stream = f"BT /F1 14 Tf 72 720 Td 18 TL {text} ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        start,
    )
    return bytes(out)


_DOI = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$", re.IGNORECASE)
_PMID = re.compile(r"^\d{1,9}$")
_PMCID = re.compile(r"^PMC\d{1,9}$", re.IGNORECASE)


class FakeServices:
    demo = True

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.runs: list[RunRequest] = []
        self.cancelled: list[str] = []
        self.saved: list[dict[str, Any]] = []

    def list_providers(self) -> list[dict[str, Any]]:
        return [dict(p) for p in CATALOGUE]

    def _provider(self, provider: str) -> dict[str, Any]:
        found = next((p for p in CATALOGUE if p["id"] == provider), None)
        if found is None:
            raise ServiceError("This provider is not in the list.")
        return found

    async def list_models(self, provider: str, base_url: str, key: str) -> list[str]:
        known = self._provider(provider)
        if known["key"] == "required" and not key:
            raise ServiceError(f"Add your {known['label']} key to see its models.")
        return list(MODELS.get(provider, []))

    async def probe(self, choice: ModelChoice) -> ProbeResult:
        known = self._provider(choice.provider)
        if not choice.base_url:
            return ProbeResult(False, False, message="Add the address of the model.")
        if known["key"] == "required" and not choice.key:
            return ProbeResult(False, True, False, message=f"Add your {known['label']} key.")
        if choice.key == "wrong":
            return ProbeResult(False, True, False, message="The provider refused this key.")
        if not choice.model:
            return ProbeResult(False, True, True, message="Pick a model.")
        return ProbeResult(
            True, True, True, True, 128_000, message=f"{choice.model} answered and can return JSON."
        )

    async def resolve(self, identifier: str) -> Resolved:
        given = identifier.strip()
        if not (_DOI.match(given) or _PMID.match(given) or _PMCID.match(given)):
            raise ServiceError("Enter a DOI, a PMID or a PMCID, such as 10.1234/abc or PMC123456.")
        if given.endswith("404"):
            raise ServiceError("No paper was found for this identifier.", 404)
        if given.endswith("403"):
            # A paper with no open licence and no open text, so the PDF must be added.
            closed = {**PAPER, "pmcid": ""}
            return Resolved(closed, source="CrossRef", open_access=False)
        text = " ".join(a[1] for a in ANSWERS.values() if a[1])
        return Resolved(
            dict(PAPER),
            text=text,
            licence="CC BY 4.0",
            source="Europe PMC",
            licence_url="https://creativecommons.org/licenses/by/4.0/",
            open_access=True,
            open_pdf=True,
        )

    async def paper_pdf(self, found: Resolved) -> bytes:
        if not found.open_pdf:
            raise ServiceError("This paper has no open licence, so its PDF is not downloaded.", 409)
        await self._pause()
        return small_pdf()

    async def _pause(self) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)

    async def start_run(self, request: RunRequest, emit: Emit) -> None:
        self.runs.append(request)
        total = len(PATHS)
        await emit({"type": "stage", "stage": "reading", "message": "Reading the paper."})
        await self._pause()
        await emit(
            {
                "type": "started",
                "model": request.choice.model,
                "promptVersion": PROMPT_VERSION,
                "pages": 0 if request.text else 3 * max(1, len(request.pdfs)),
                "characters": len(request.text) if request.text else 18_000,
            }
        )
        if len(request.pdfs) > 1:
            await emit(
                {
                    "type": "warning",
                    "code": "hidden_text",
                    "message": "Some text that a reader cannot see was left out.",
                    "document": 1,
                    "page": 2,
                }
            )
        if request.mode == "short-context":
            await emit(
                {
                    "type": "stage",
                    "stage": "indexing",
                    "message": "Finding the passages of the paper.",
                }
            )
            await self._pause()
        await emit(
            {
                "type": "stage",
                "stage": "checking",
                "message": "Checking that the paper uses machine learning.",
            }
        )
        await self._pause()
        await emit(
            {"type": "gate", "isMachineLearning": True, "reason": "It trains a random forest."}
        )
        if request.publication is None and request.mode in ("large", "short-context"):
            for name in ("title", "authors", "year", "doi"):
                await emit({"type": "publication", "field": name, "value": PAPER[name], "page": 1})
        await emit({"type": "stage", "stage": "drafting", "message": "Drafting answers."})
        await emit({"type": "progress", "done": 0, "total": total})
        for done, path in enumerate(PATHS, start=1):
            await self._pause()
            value, quote, page, verified = ANSWERS[path]
            await emit(
                {
                    "type": "answer",
                    "path": path,
                    "value": value,
                    "quote": quote,
                    "page": page,
                    "document": 0,
                    "quoteVerified": verified,
                }
            )
            await emit({"type": "progress", "done": done, "total": total})
        if request.mode in ("large", "short-context"):
            await emit(
                {"type": "stage", "stage": "reviewing", "message": "Checking the answers together."}
            )
            await self._pause()
            await emit(
                {
                    "type": "review",
                    "kind": "unsupported",
                    "paths": ["optimization/config"],
                    "reason": "The maximum depth is not stated in the paper.",
                    "changed": False,
                }
            )
        if request.mode == "short-context":
            await emit(
                {
                    "type": "review",
                    "kind": "other_model",
                    "paths": ["model/duration"],
                    "reason": "The run time is of a tool the paper only uses.",
                    "changed": True,
                }
            )
        await emit({"type": "usage", "inputTokens": 24_000, "outputTokens": 3_100, "costUsd": None})
        await emit({"type": "done", "answers": total})

    async def cancel(self, run_id: str) -> None:
        self.cancelled.append(run_id)

    async def export(
        self, answers: list[Answer], publication: Mapping[str, str], run: RunInfo
    ) -> Exported:
        return Exported(
            entry=report.document(answers, publication),
            evidence=report.evidence(answers, run),
        )

    async def registry_test(self, registry_url: str, token: str) -> RegistryCheck:
        if not token.startswith("drs_"):
            return RegistryCheck(False, "This is not a Registry token, which starts with drs_.")
        if token == "drs_expired":  # noqa: S105 - a stand-in value
            return RegistryCheck(
                False, "This token has expired, so make a new one on your account page."
            )
        return RegistryCheck(
            True, "The Registry accepted your token.", "Demo account", "2027-03-01"
        )

    async def registry_save(
        self,
        registry_url: str,
        token: str,
        answers: list[Answer],
        publication: Mapping[str, str],
        run: RunInfo,
        entry_id: str | None = None,
    ) -> Saved:
        check = await self.registry_test(registry_url, token)
        if not check.ok:
            raise ServiceError(check.message, 403)
        found = next((s for s in self.saved if s["id"] == entry_id), None)
        if found is not None:
            found.update(answers=answers, publication=dict(publication))
        else:
            entry_id = f"demo-{len(self.saved) + 1}"
            self.saved.append(
                {"id": entry_id, "answers": answers, "publication": dict(publication)}
            )
        return Saved(
            entry_id,
            f"{registry_url.rstrip('/')}/submit/{entry_id}",
            "The answers are saved as a draft.",
        )
