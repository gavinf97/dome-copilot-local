import logging

import httpx
import pytest

from dome_copilot.core.fields import NULL_TEXT, PATHS, SECTIONS
from dome_copilot.registry import (
    Answer,
    BadAddress,
    BadToken,
    Conflict,
    InvalidInput,
    NotAllowed,
    NotFound,
    RateLimited,
    RegistryClient,
    ServerFault,
    TokenRefused,
    Unprocessable,
    Unreachable,
    registry_address,
)
from dome_copilot.registry.client import MAX_QUOTE, MAX_VALUE

from .fake_registry import ALLOWED, OTHER_TOKEN, TOKEN, FakeRegistry

SITE = "https://registry.example.org"


def document(doi="10.1000/known", title="A paper", **values):
    """A DOME v1.0.0 document and its evidence, with an answer for every field."""
    entry = {
        "x-dome-schema-version": "1.0.0",
        "publication": {
            "title": title,
            "authors": "A B",
            "journal": "J",
            "year": "2024",
            "doi": doi,
            "pmid": "",
            "pmcid": "",
            "tags": ["proteins"],
        },
        "public": False,
        "isAiGenerated": True,
        "tags": ["proteins"],
    }
    fields = {}
    for section, names in SECTIONS.items():
        entry[section] = {}
        for name in names:
            path = f"{section}/{name}"
            value = values.get(path.replace("/", "__"), f"Answer for {path}.")
            entry[section][name] = value
            fields[path] = {
                "quote": f"Quote for {path}",
                "page": 2,
                "document": 0,
                "quoteVerified": True,
                "model": "m",
                "host": None,
                "promptVersion": "p",
            }
    return entry, {"schemaVersion": "1.0.0", "fields": fields}


@pytest.fixture
def fake():
    return FakeRegistry()


@pytest.fixture
def client(fake):
    with RegistryClient(SITE, TOKEN, transport=fake.transport) as found:
        yield found


def answer_calls(fake):
    return [body for method, _, body in fake.calls if method == "PATCH"]


# The happy path


def test_save_entry_makes_a_draft_from_the_doi_with_all_21_answers(client, fake):
    entry, evidence = document(model__duration=NULL_TEXT)
    result = client.save_entry(entry, evidence)

    assert result.created
    assert result.entry_id == "e1"
    assert result.url == f"{SITE}/submit/e1"
    assert result.saved == list(PATHS)
    assert result.refused == []
    assert result.duplicates == [{"id": "old1", "title": "A known paper"}]
    saved = fake.entries["e1"]
    assert saved.publication["title"] == "A known paper"
    assert saved.publication["tags"] == ["proteins"]
    assert saved.content["dataset"]["provenance"] == "Answer for dataset/provenance."
    assert saved.provenance["dataset/provenance"] == {
        "source": "agent_skill",
        "accepted": False,
        "quote": "Quote for dataset/provenance",
        "page": 2,
    }
    assert result.rev == saved.rev
    assert [(m, p) for m, p, _ in fake.calls] == [
        ("POST", "/api/entries"),
        ("PATCH", "/api/entries/e1/working"),
    ]


def test_an_identifier_goes_with_tags_only_so_the_found_title_stays(client, fake):
    client.save_entry(*document(title="A title the model read"))
    _, _, body = fake.calls[0]
    assert body == {"identifier": "10.1000/known", "publication": {"tags": ["proteins"]}}


def test_every_answer_is_sent_as_an_agent_draft_with_its_evidence(client, fake):
    client.save_entry(*document(model__duration=NULL_TEXT))
    sent = {a["path"]: a for a in answer_calls(fake)[0]["answers"]}
    assert set(sent) == set(PATHS)
    assert all(a["source"] == "agent_skill" for a in sent.values())
    assert sent["dataset/splits"] == {
        "path": "dataset/splits",
        "value": "Answer for dataset/splits.",
        "source": "agent_skill",
        "quote": "Quote for dataset/splits",
        "page": 2,
    }


def test_nothing_found_is_sent_as_the_website_sends_it(client, fake):
    client.save_entry(*document(model__duration=NULL_TEXT))
    sent = {a["path"]: a for a in answer_calls(fake)[0]["answers"]}
    assert sent["model/duration"] == {
        "path": "model/duration",
        "value": NULL_TEXT,
        "source": "agent_skill",
    }


@pytest.mark.parametrize("value", [NULL_TEXT, "not enough information is available.", "", "   "])
def test_an_answer_that_says_nothing_carries_no_quote_or_page(value):
    sent = Answer("model/output", value, quote="Some words", page=4).payload()
    assert sent == {"path": "model/output", "value": value, "source": "agent_skill"}


def test_a_blank_answer_is_left_out_so_an_earlier_draft_stays(client, fake):
    entry = fake.add("d1")
    entry.content["dataset"]["splits"] = "An older agent draft"
    entry.provenance["dataset/splits"] = {"source": "agent_skill", "accepted": False}
    blanks = document(dataset__splits="", dataset__redundancy="  ", model__duration=NULL_TEXT)
    result = client.save_entry(*blanks, entry_id="d1")
    assert entry.content["dataset"]["splits"] == "An older agent draft"
    assert entry.provenance["dataset/splits"]["source"] == "agent_skill"
    assert result.blank == ["dataset/splits", "dataset/redundancy"]
    sent = {a["path"]: a for a in answer_calls(fake)[0]["answers"]}
    assert "dataset/splits" not in sent
    assert "dataset/redundancy" not in sent
    assert sent["model/duration"]["value"] == NULL_TEXT
    assert "dataset/splits" not in result.saved


def test_saving_the_same_document_again_sends_nothing(client, fake):
    first = client.save_entry(*document())
    again = client.save_entry(*document(), entry_id=first.entry_id)
    assert again.saved == []
    assert again.unchanged == list(PATHS)
    assert len(answer_calls(fake)) == 1


def test_whoami_check_counts_the_persons_entries(client, fake):
    fake.add("a1")
    fake.add("b1", owner="someone else")
    assert client.whoami_check() == 1
    assert fake.calls == [("GET", "/api/my/entries", None)]


def test_resolve_and_create_draft_and_get_working(client, fake):
    assert client.resolve("PMC123")["publication"]["title"] == "An open paper"
    made = client.create_draft(publication={"title": "Typed", "year": "20x4", "journal": "J"})
    assert fake.calls[-1][2] == {"publication": {"title": "Typed"}}
    assert client.get_working(made["id"])["rev"] == made["rev"]


def test_a_doi_that_is_not_found_falls_back_to_the_next_identifier(client, fake):
    entry, evidence = document(doi="10.1000/unknown")
    entry["publication"]["pmcid"] = "PMC123"
    result = client.save_entry(entry, evidence)
    assert fake.entries[result.entry_id].publication["title"] == "An open paper"


def test_with_no_identifier_found_the_draft_is_made_from_the_publication(client, fake):
    result = client.save_entry(*document(doi="10.1000/unknown", title="Typed title"))
    created = [body for method, path, body in fake.calls if path == "/api/entries"]
    assert created[-1]["publication"]["title"] == "Typed title"
    assert "journal" not in created[-1]["publication"]
    assert fake.entries[result.entry_id].publication["title"] == "Typed title"


def test_with_no_identifier_found_and_no_title_nothing_is_made(client, fake):
    with pytest.raises(InvalidInput, match="no title"):
        client.save_entry(*document(doi="10.1000/unknown", title=""))
    assert fake.entries == {}


def test_draft_url_is_the_editor_page_of_the_website(client):
    assert client.draft_url("AbC_1-2") == f"{SITE}/submit/AbC_1-2"
    assert client.account_url == f"{SITE}/account#tokens"
    with pytest.raises(InvalidInput):
        client.draft_url("../admin")


# Saved elsewhere


def test_save_answers_raises_conflict_with_the_current_rev(client, fake):
    entry = fake.add("d1")
    entry.rev = 5
    with pytest.raises(Conflict) as raised:
        client.save_answers("d1", 4, [Answer("model/output", "A score")])
    assert raised.value.current_rev == 5
    assert "reload it and try again" in raised.value.message


def test_a_409_reloads_the_draft_and_saves_again(client, fake):
    fake.add("d1")
    fake.saves_elsewhere = 1
    result = client.save_entry(*document(), entry_id="d1")
    assert [(m, p) for m, p, _ in fake.calls] == [
        ("GET", "/api/entries/d1/working"),
        ("PATCH", "/api/entries/d1/working"),
        ("GET", "/api/entries/d1/working"),
        ("PATCH", "/api/entries/d1/working"),
    ]
    assert [c[2]["rev"] for c in fake.calls if c[0] == "PATCH"] == [1, 2]
    assert result.saved == list(PATHS)
    assert result.rev == fake.entries["d1"].rev == 3


def test_a_draft_that_keeps_changing_gives_up(client, fake):
    entry = fake.add("d1")

    def elsewhere(found):
        found.rev += 1

    fake.before_patch = elsewhere
    with pytest.raises(Conflict):
        client.save_entry(*document(), entry_id="d1")
    assert len(answer_calls(fake)) == 3
    assert entry.content["dataset"]["provenance"] == ""


def test_an_entry_with_the_reviewers_is_not_changed(client, fake):
    fake.add("d1").state = "submitted"
    with pytest.raises(Conflict, match="with the reviewers"):
        client.save_entry(*document(), entry_id="d1")
    assert answer_calls(fake) == []


# A person's answers


def test_answers_a_person_wrote_are_left_and_reported(client, fake):
    entry = fake.add("d1")
    entry.person_writes("dataset/provenance", "Written by a person")
    entry.content["model"]["output"] = "Accepted draft"
    entry.provenance["model/output"] = {"source": "agent_skill", "accepted": True}
    result = client.save_entry(*document(), entry_id="d1")
    assert {r["path"] for r in result.refused} == {"dataset/provenance", "model/output"}
    assert len(result.saved) == 19
    assert entry.content["dataset"]["provenance"] == "Written by a person"
    assert entry.content["model"]["output"] == "Accepted draft"


def test_an_answer_written_during_the_save_is_reported_and_the_rest_is_saved(client, fake):
    entry = fake.add("d1")

    def person(found):
        if not found.content["evaluation"]["method"]:
            found.content["evaluation"]["method"] = "Typed just now"
            found.provenance["evaluation/method"] = {"source": "manual", "accepted": True}

    fake.before_patch = person
    result = client.save_entry(*document(), entry_id="d1")
    assert result.refused == [
        {
            "path": "evaluation/method",
            "message": "A person wrote or accepted this answer, so change it on the website.",
        }
    ]
    assert len(result.saved) == 20
    assert entry.content["evaluation"]["method"] == "Typed just now"
    assert entry.content["dataset"]["provenance"] == "Answer for dataset/provenance."
    patches = answer_calls(fake)
    assert len(patches) == 2
    assert patches[0]["rev"] == patches[1]["rev"]


def test_a_422_about_something_else_is_raised(client, fake):
    fake.queued += [
        httpx.Response(200, json=fake.add("d1").view()),
        httpx.Response(
            422,
            json={
                "message": "The year must have four digits.",
                "problems": [{"path": "publication/year", "message": "x"}],
            },
        ),
    ]
    with pytest.raises(Unprocessable, match="four digits"):
        client.save_entry(*document(), entry_id="d1")


@pytest.mark.parametrize(
    "message", ["The answer is longer than 20,000 characters.", "", "A person wrote it."]
)
def test_a_422_on_an_answer_for_another_reason_is_raised_with_its_words(client, fake, message):
    fake.queued += [
        httpx.Response(200, json=fake.add("d1").view()),
        httpx.Response(
            422,
            json={
                "message": "Some answers could not be saved.",
                "problems": [{"path": "dataset/provenance", "message": message}],
            },
        ),
    ]
    with pytest.raises(Unprocessable) as raised:
        client.save_entry(*document(), entry_id="d1")
    assert raised.value.problems == [{"path": "dataset/provenance", "message": message}]
    assert raised.value.with_problems().endswith(message)
    assert len(answer_calls(fake)) == 1


# Every error


@pytest.mark.parametrize(
    ("status", "kind", "words"),
    [
        (401, TokenRefused, "make a new one on your account page at https://registry"),
        (403, NotAllowed, "can only read and edit your own drafts"),
        (404, NotFound, "check the id"),
        (410, NotFound, "removed"),
        (409, Conflict, "reload it and try again"),
        (422, Unprocessable, "Some answers could not be saved."),
        (400, Unprocessable, "property should not exist"),
        (429, RateLimited, "wait a minute"),
        (500, ServerFault, "try again in a few minutes"),
        (503, ServerFault, "try again in a few minutes"),
        (302, ServerFault, "check the Registry address"),
    ],
)
def test_each_refusal_has_its_own_error_and_a_plain_sentence(client, fake, status, kind, words):
    bodies = {
        422: {
            "message": "Some answers could not be saved.",
            "problems": [{"path": "model/output", "message": "No."}],
        },
        400: {"message": ["property should not exist"]},
    }
    fake.queued.append(
        httpx.Response(
            status,
            json=bodies.get(status, {"message": "x"}),
            headers={"Location": "https://elsewhere.example"},
        )
    )
    with pytest.raises(kind) as raised:
        client.whoami_check()
    error = raised.value
    assert words in error.message
    assert TOKEN not in error.message
    assert chr(0x2013) not in error.message
    assert chr(0x2014) not in error.message
    if status == 422:
        assert error.problems == [{"path": "model/output", "message": "No."}]


def test_a_429_says_how_long_to_wait(client, fake):
    fake.queued.append(httpx.Response(429, headers={"Retry-After": "42"}))
    with pytest.raises(RateLimited) as raised:
        client.resolve("10.1000/known")
    assert raised.value.retry_after == 42


def test_a_wrong_token_is_refused_by_the_registry(fake):
    wrong = RegistryClient(SITE, "drs_" + "Z" * 43, transport=fake.transport)
    with wrong, pytest.raises(TokenRefused, match="wrong or has expired"):
        wrong.whoami_check()


def test_a_token_cannot_open_another_persons_draft(fake):
    fake.add("d1")
    other = RegistryClient(SITE, OTHER_TOKEN, transport=fake.transport)
    with other, pytest.raises(NotFound):
        other.get_working("d1")


def test_the_registry_refuses_submit_for_a_token(client, fake):
    fake.add("d1")
    with pytest.raises(NotAllowed):
        client._call("POST", "/entries/d1/submit", json={"rev": 1})


@pytest.mark.parametrize(
    "fault", [httpx.ConnectError("down"), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("x")]
)
def test_no_network_gives_unreachable(fault):
    def handler(request):
        raise fault

    offline = RegistryClient(SITE, TOKEN, transport=httpx.MockTransport(handler))
    with offline, pytest.raises(Unreachable, match=r"registry\.example\.org"):
        offline.whoami_check()


def test_an_answer_that_is_not_json_is_a_server_fault(client, fake):
    fake.queued.append(httpx.Response(200, text="<html>A login page</html>"))
    with pytest.raises(ServerFault, match="cannot read"):
        client.whoami_check()


# Limits


def test_an_answer_at_the_limit_is_sent(client, fake):
    fake.add("d1")
    client.save_answers("d1", 1, [Answer("model/output", "x" * MAX_VALUE)])
    assert len(fake.entries["d1"].content["model"]["output"]) == MAX_VALUE


def test_an_answer_over_the_limit_stops_the_save_before_anything_is_sent(client, fake):
    with pytest.raises(InvalidInput, match="shorten it") as raised:
        client.save_entry(*document(model__output="x" * (MAX_VALUE + 1)))
    assert raised.value.paths == ["model/output"]
    assert fake.calls == []


def test_a_long_quote_is_cut_at_a_word_to_the_limit():
    quote = " ".join(["word"] * 1000)
    sent = Answer("model/output", "A value", quote=quote, page=3).payload()
    assert len(sent["quote"]) <= MAX_QUOTE
    assert quote.startswith(sent["quote"])
    assert sent["quote"].endswith("word")


@pytest.mark.parametrize("page", [0, -1, 100_001, True, "3", 2.0])
def test_a_page_the_registry_would_refuse_is_left_out(page):
    assert "page" not in Answer("model/output", "A value", quote="q", page=page).payload()


def test_at_most_21_answers_each_once_and_known(client, fake):
    fake.add("d1")
    with pytest.raises(InvalidInput, match="once"):
        client.save_answers("d1", 1, [Answer("model/output", "a"), Answer("model/output", "b")])
    with pytest.raises(InvalidInput, match="not one of the 21"):
        client.save_answers("d1", 1, [Answer("model/colour", "a")])
    with pytest.raises(InvalidInput, match="must be text"):
        client.save_answers("d1", 1, [{"path": "model/output", "value": 3}])
    assert fake.calls == []
    client.save_answers("d1", 1, [{"path": p, "value": "v"} for p in PATHS])
    assert len(answer_calls(fake)[0]["answers"]) == 21


def test_other_limits(client, fake):
    fake.add("d1")
    with pytest.raises(InvalidInput):
        client.save_answers("d1", 1, [], change_note="x" * 2001)
    with pytest.raises(InvalidInput):
        client.save_answers("d1", -1, [])
    with pytest.raises(InvalidInput):
        client.resolve("x" * 501)
    with pytest.raises(InvalidInput):
        client.create_draft()
    assert fake.calls == []
    client.save_answers("d1", 1, [], change_note="x" * 2000)
    long = {
        "title": "t" * 1500,
        "tags": [f"tag{i}" for i in range(60)] + ["x" * 101],
        "doi": "d" * 301,
        "year": 2024,
    }
    client.create_draft(publication=long)
    sent = fake.calls[-1][2]["publication"]
    assert len(sent["title"]) == 1000
    assert len(sent["tags"]) == 50
    assert "doi" not in sent
    assert sent["year"] == "2024"


# Submit is never called


def test_submit_is_never_called_and_every_call_is_open_to_a_token(client, fake):
    first = client.save_entry(*document())
    fake.entries[first.entry_id].person_writes("model/output", "Mine")
    client.save_entry(*document(model__output="Changed"), entry_id=first.entry_id)
    client.whoami_check()
    client.resolve("10.1000/known")
    assert fake.calls
    for method, path, _ in fake.calls:
        assert "submit" not in path
        assert any(m == method and r.match(path) for m, r in ALLOWED), (method, path)


def test_the_client_has_no_way_to_submit():
    names = [n.lower() for n in dir(RegistryClient)]
    assert not [n for n in names if "submit" in n or "discard" in n or "delete" in n]


# The token stays hidden


def test_the_token_is_not_in_repr_or_str(client):
    assert TOKEN not in repr(client)
    assert TOKEN not in str(client)
    assert "hidden" in repr(client)
    assert TOKEN not in repr(client._http.auth)
    assert TOKEN not in repr(client._http.headers)


def test_the_token_is_sent_as_a_bearer_header(fake):
    seen = []

    def handler(request):
        seen.append(request.headers["authorization"])
        return fake.handle(request)

    with RegistryClient(SITE, TOKEN, transport=httpx.MockTransport(handler)) as found:
        found.whoami_check()
    assert seen == [f"Bearer {TOKEN}"]


def test_the_token_is_not_logged(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    client.save_entry(*document())
    fake.queued.append(httpx.Response(401, json={"message": "no"}))
    with pytest.raises(TokenRefused):
        client.whoami_check()
    assert TOKEN not in caplog.text


def test_a_token_in_the_wrong_form_is_refused_without_showing_it(fake):
    with pytest.raises(BadToken) as raised:
        RegistryClient(SITE, "sk-not-a-registry-token", transport=fake.transport)
    assert "sk-not-a-registry-token" not in raised.value.message
    assert fake.calls == []


# The address


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("https://registry.dome-ml.org/", "https://registry.dome-ml.org"),
        ("https://registry.dome-ml.org/api", "https://registry.dome-ml.org"),
        ("http://localhost:8180", "http://localhost:8180"),
        ("http://127.0.0.1:8180/", "http://127.0.0.1:8180"),
        ("https://Example.org/registry", "https://example.org/registry"),
    ],
)
def test_registry_address(typed, found):
    assert registry_address(typed) == found


@pytest.mark.parametrize(
    "typed",
    [
        "http://registry.dome-ml.org",
        "ftp://example.org",
        "registry.dome-ml.org",
        "",
        "https://user:pw@example.org",
        "https://example.org/?q=1",
        "https://example.org:99999",
    ],
)
def test_registry_address_refused(typed):
    with pytest.raises(BadAddress):
        registry_address(typed)


def test_an_entry_with_no_title_or_identifier_asks_for_the_title(client, fake):
    with pytest.raises(InvalidInput) as raised:
        client.save_entry(*document(doi="", title=""))
    assert raised.value.message == (
        "The entry has no title, so add the title of the paper and try again."
    )
    assert fake.entries == {}
