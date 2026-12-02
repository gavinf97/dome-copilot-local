"""Faults that reach the caller. Messages are fixed sentences with no provider or paper text."""

CODES = frozenset(
    {
        "bad_pdf",
        "no_text",
        "not_ml",
        "key_refused",
        "quota",
        "provider_down",
        "too_long",
        "cost_cap",
        "internal",
    }
)


class RunError(Exception):
    """Ends a run, or one part of it. The text is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        if code not in CODES:
            raise ValueError("unknown error code")
        super().__init__(code)
        self.code = code
        self.message = message
