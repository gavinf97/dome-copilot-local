import json

import httpx
import pytest

from dome_copilot.core.fields import PATHS, SECTIONS
from dome_copilot.registry import (
    BadToken,
    Conflict,
    DepositClient,
    InvalidInput,
    RegistryClient,
    ServerFault,
    TokenRefused,
    client_for,
    deposit_payload,
    is_any_token,
)

from .test_client import document

SITE = "https://registry.example.org"
DEPOSIT = "dome_" + "a" * 43
PERSONAL = "drs_" + "b" * 43


class FakeV1:
    """The current Registry's deposit endpoint: GET and POST /api/deposit with a deposit token."""

    def __init__(self, token=DEPOSIT):
        self.token = token
        self.sent = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"message": "nope"})
        if request.url.path == "/api/deposit" and request.method == "GET":
            return httpx.Response(200, json={"name": "Alice", "orcid": "0000-0002-0000-0001"})
        if request.url.path == "/api/deposit" and request.method == "POST":
            self.sent.append(json.loads(request.content))
            return httpx.Response(201, json={"shortid": "abc123XYZ0", "uuid": "u", "public": False})
        return httpx.Response(404)


def client(fake=None, token=DEPOSIT):
    fake = fake or FakeV1()
    return DepositClient(SITE, token, transport=httpx.MockTransport(fake)), fake


def test_client_for_picks_by_token():
    assert isinstance(client_for(SITE, DEPOSIT), DepositClient)
    assert isinstance(client_for(SITE, PERSONAL), RegistryClient)
    assert is_any_token(DEPOSIT)
    assert is_any_token(PERSONAL)
    assert not is_any_token("dome_short")
    assert not is_any_token("other_" + "a" * 43)


def test_bad_token_is_refused_before_any_call():
    with pytest.raises(BadToken) as caught:
        DepositClient(SITE, "dome_short")
    assert "/tokens" in caught.value.message


def test_token_never_shown():
    c, _ = client()
    assert DEPOSIT not in repr(c)
    assert DEPOSIT not in str(c)


def test_whoami():
    c, _ = client()
    assert c.whoami() == {"name": "Alice", "orcid": "0000-0002-0000-0001"}
    assert c.whoami_check() == 0


def test_payload_has_every_field_as_text_and_no_quotes():
    entry, evidence = document()
    body = deposit_payload(entry, evidence)
    assert set(body) == {"publication", *SECTIONS}
    for section, names in SECTIONS.items():
        assert set(body[section]) == set(names)
        assert all(isinstance(v, str) for v in body[section].values())
    assert body["publication"]["title"] == "A paper"
    assert body["publication"]["tags"] == ["proteins"]
    assert "quote" not in json.dumps(body)
    assert "page" not in json.dumps(body)


def test_payload_needs_a_title():
    entry, evidence = document(title="")
    with pytest.raises(InvalidInput):
        deposit_payload(entry, evidence)


def test_save_makes_one_private_entry_and_links_to_it():
    c, fake = client()
    entry, evidence = document()
    result = c.save_entry(entry, evidence)
    assert len(fake.sent) == 1
    assert result.entry_id == "abc123XYZ0"
    assert result.url == f"{SITE}/review/abc123XYZ0"
    assert result.created is True
    assert sorted(result.saved + result.blank) == sorted(PATHS)


def test_save_again_does_not_make_a_second_entry():
    c, fake = client()
    entry, evidence = document()
    with pytest.raises(Conflict) as caught:
        c.save_entry(entry, evidence, entry_id="abc123XYZ0")
    assert fake.sent == []
    assert "/review/abc123XYZ0" in caught.value.message


def test_refused_token_points_to_the_tokens_page():
    c, _ = client(fake=FakeV1(token="dome_" + "z" * 43))
    with pytest.raises(TokenRefused) as caught:
        c.whoami_check()
    assert f"{SITE}/tokens" in caught.value.message
    assert DEPOSIT not in caught.value.message


def test_no_redirects_are_followed():
    def redirect(request):
        return httpx.Response(302, headers={"Location": "https://elsewhere.example/steal"})

    c = DepositClient(SITE, DEPOSIT, transport=httpx.MockTransport(redirect))
    with pytest.raises(ServerFault, match="302"):
        c.whoami_check()
