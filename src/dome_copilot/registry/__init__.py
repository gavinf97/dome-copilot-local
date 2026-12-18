"""The link to DOME Registry: save a draft with a token. A token cannot submit or publish.

A personal token (drs_) goes to DOME Registry v3, a deposition token (dome_) to the current
Registry. `client_for` picks the right client from the token."""

from .client import (
    AGENT_SOURCE,
    Answer,
    RegistryClient,
    SaveResult,
    answers_from_entry,
    check_answers,
    clean_publication,
    registry_address,
    says_nothing,
    working_payload,
)
from .deposit import (
    DEPOSIT_TOKEN_FORM,
    DepositClient,
    client_for,
    deposit_payload,
    is_any_token,
    is_deposit_token,
)
from .errors import (
    BadAddress,
    BadToken,
    Conflict,
    InvalidInput,
    NotAllowed,
    NotFound,
    RateLimited,
    RegistryError,
    ServerFault,
    TokenRefused,
    Unprocessable,
    Unreachable,
)

__all__ = [
    "AGENT_SOURCE",
    "DEPOSIT_TOKEN_FORM",
    "Answer",
    "BadAddress",
    "BadToken",
    "Conflict",
    "DepositClient",
    "InvalidInput",
    "NotAllowed",
    "NotFound",
    "RateLimited",
    "RegistryClient",
    "RegistryError",
    "SaveResult",
    "ServerFault",
    "TokenRefused",
    "Unprocessable",
    "Unreachable",
    "answers_from_entry",
    "check_answers",
    "clean_publication",
    "client_for",
    "deposit_payload",
    "is_any_token",
    "is_deposit_token",
    "registry_address",
    "says_nothing",
    "working_payload",
]
