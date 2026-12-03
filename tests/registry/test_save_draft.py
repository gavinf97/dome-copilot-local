"""`dome-copilot save-draft` and the page's Registry calls, against the stand-in Registry."""

import asyncio
import json

import httpx
import pytest

from dome_copilot import registry
from dome_copilot.cli import main
from dome_copilot.core.fields import NULL_TEXT, PATHS
from dome_copilot.entry import build
from dome_copilot.server.services import Answer, RunInfo, ServiceError
from dome_copilot.server.wiring import RealServices

from .fake_registry import TOKEN, FakeRegistry

SITE = "https://registry.example.org"


@pytest.fixture
def fake(monkeypatch):
    found = FakeRegistry()
    real = registry.RegistryClient

    def client(site, token, **given):
        return real(site, token, transport=found.transport, **given)

    monkeypatch.setattr(registry, "RegistryClient", client)
    monkeypatch.delenv("DOME_COPILOT_REGISTRY_URL", raising=False)
    monkeypatch.delenv("DOME_COPILOT_REGISTRY_TOKEN", raising=False)
    return found


def made(blank=("model/duration",)):
    """An entry and its evidence as `dome-copilot run` saves them."""
    events = [{"type": "started", "model": "m-1", "promptVersion": "p-2"}]
    for path in PATHS:
        if path in blank:
            continue
        value = NULL_TEXT if path == "model/output" else f"Answer for {path}."
        events.append(
            {
                "type": "answer",
                "path": path,
                "value": value,
                "quote": "A quote",
                "page": 2,
                "quoteVerified": True,
            }
        )
    events.append({"type": "done", "answers": len(PATHS)})
    draft = build(events, publication={"title": "A paper", "doi": "10.1000/known"})
    return draft.entry, draft.evidence


@pytest.fixture
def files(tmp_path):
    entry, evidence = made()
    (tmp_path / "entry.json").write_text(json.dumps(entry))
    (tmp_path / "evidence.json").write_text(json.dumps(evidence))
    return tmp_path


def save_draft(files, *more):
    return main(
        ["save-draft", str(files / "entry.json"), "--evidence", str(files / "evidence.json"), *more]
    )


def test_a_dry_run_sends_nothing_and_needs_no_token(files, fake, capsys):
    assert save_draft(files, "--registry", SITE, "--dry-run") == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["registry"] == SITE
    assert plan["blank"] == ["model/duration"]
    sent = {a["path"]: a for a in plan["answers"]}
    assert "model/duration" not in sent
    assert sent["model/output"] == {
        "path": "model/output",
        "value": NULL_TEXT,
        "source": "agent_skill",
    }
    assert sent["dataset/splits"]["quote"] == "A quote"
    assert fake.calls == []


def test_save_draft_saves_with_the_token_from_the_environment(files, fake, monkeypatch, capsys):
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_URL", SITE)
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_TOKEN", TOKEN)
    assert save_draft(files) == 0
    out, err = capsys.readouterr()
    assert out.strip() == f"{SITE}/submit/e1"
    assert TOKEN not in out + err
    saved = fake.entries["e1"]
    assert saved.content["dataset"]["splits"] == "Answer for dataset/splits."
    assert saved.content["model"]["output"] == NULL_TEXT
    assert saved.content["model"]["duration"] == ""
    assert "blank" in err


def test_save_draft_needs_an_address_and_a_token(files, fake, monkeypatch, capsys):
    assert save_draft(files) == 2
    assert "--registry" in capsys.readouterr().err
    assert save_draft(files, "--registry", SITE) == 2
    assert "DOME_COPILOT_REGISTRY_TOKEN" in capsys.readouterr().err
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_TOKEN", "drs_" + "Z" * 43)
    assert save_draft(files, "--registry", SITE) == 5
    assert fake.entries == {}


def test_save_draft_refuses_an_entry_that_does_not_fit(files, fake, capsys):
    entry = json.loads((files / "entry.json").read_text())
    entry["isAiGenerated"] = False
    (files / "entry.json").write_text(json.dumps(entry))
    assert save_draft(files, "--registry", SITE, "--dry-run") == 1
    assert fake.calls == []


def test_the_page_tests_the_token(fake):
    found = asyncio.run(RealServices().registry_test(SITE, TOKEN))
    assert found.ok is True
    refused = asyncio.run(RealServices().registry_test(SITE, "drs_" + "Z" * 43))
    assert refused.ok is False
    assert "token" in refused.message


def test_the_page_saves_a_draft_and_leaves_out_blank_answers(fake):
    answers = [Answer(path, f"Answer for {path}.", "A quote", 2, 0, True) for path in PATHS[1:]]
    run = RunInfo(provider="custom", model="m-1", prompt_version="p-2")
    saved = asyncio.run(
        RealServices().registry_save(SITE, TOKEN, answers, {"doi": "10.1000/known"}, run)
    )
    assert saved.url == f"{SITE}/submit/{saved.entry_id}"
    assert "1 blank answer was not sent." in saved.message
    entry = fake.entries[saved.entry_id]
    assert entry.content["dataset"]["provenance"] == ""
    assert entry.content["dataset"]["splits"] == "Answer for dataset/splits."


def test_a_registry_fault_is_never_a_401_for_the_page(fake):
    run = RunInfo(provider="custom", model="m-1")
    with pytest.raises(ServiceError) as raised:
        asyncio.run(RealServices().registry_save(SITE, "drs_" + "Z" * 43, [], {"doi": "x"}, run))
    assert raised.value.status != 401


def test_the_page_gets_what_the_registry_said_about_each_answer(fake):
    said = "The answer is longer than 20,000 characters."
    fake.queued += [
        httpx.Response(200, json=fake.add("d1").view()),
        httpx.Response(
            422,
            json={
                "message": "Some answers could not be saved.",
                "problems": [{"path": "dataset/provenance", "message": said}],
            },
        ),
    ]
    answers = [Answer(path, f"Answer for {path}.", "A quote", 2, 0, True) for path in PATHS]
    run = RunInfo(provider="custom", model="m-1")

    with pytest.raises(ServiceError) as raised:
        asyncio.run(
            RealServices().registry_save(SITE, TOKEN, answers, {"doi": "10.1000/known"}, run)
        )
    assert raised.value.message == f"Some answers could not be saved. dataset/provenance: {said}"
    assert raised.value.status == 400


def test_saving_again_with_the_id_makes_no_second_draft(fake):
    answers = [Answer(path, f"Answer for {path}.", "A quote", 2, 0, True) for path in PATHS]
    run = RunInfo(provider="custom", model="m-1")
    services = RealServices()
    first = asyncio.run(services.registry_save(SITE, TOKEN, answers, {"doi": "10.1000/known"}, run))
    again = asyncio.run(
        services.registry_save(
            SITE, TOKEN, answers, {"doi": "10.1000/known"}, run, entry_id=first.entry_id
        )
    )
    assert again.entry_id == first.entry_id
    assert len(fake.entries) == 1


def test_a_draft_that_is_gone_is_made_again(fake):
    answers = [Answer(path, f"Answer for {path}.", "A quote", 2, 0, True) for path in PATHS]
    run = RunInfo(provider="custom", model="m-1")
    saved = asyncio.run(
        RealServices().registry_save(
            SITE, TOKEN, answers, {"doi": "10.1000/known"}, run, entry_id="gone"
        )
    )
    assert saved.entry_id != "gone"
    assert list(fake.entries) == [saved.entry_id]


def test_a_draft_made_before_a_refusal_is_given_back_for_the_retry(fake):
    fake.queued += [
        httpx.Response(200, json=fake.add("made-1").view()),
        httpx.Response(422, json={"message": "Something else.", "problems": []}),
    ]
    answers = [Answer(path, f"Answer for {path}.", "A quote", 2, 0, True) for path in PATHS]
    run = RunInfo(provider="custom", model="m-1")
    with pytest.raises(ServiceError) as raised:
        asyncio.run(
            RealServices().registry_save(SITE, TOKEN, answers, {"doi": "10.1000/known"}, run)
        )
    assert raised.value.entry_id == "made-1"


def test_a_quote_that_was_not_found_is_not_sent():
    from dome_copilot.registry import working_payload

    entry, evidence = made()
    path = next(iter(evidence["fields"]))
    evidence["fields"][path]["quoteVerified"] = False
    sent = {a["path"]: a for a in working_payload(entry, evidence)["answers"]}
    assert "quote" not in sent.get(path, {})
    assert "page" not in sent.get(path, {})


def test_saving_the_same_paper_again_asks_for_the_draft_id(files, fake, monkeypatch, capsys):
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_URL", SITE)
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_TOKEN", TOKEN)
    assert save_draft(files) == 0
    capsys.readouterr()
    assert save_draft(files) == 2
    err = capsys.readouterr().err
    assert "already has an entry" in err
    assert "e1" in err
    assert "--entry-id" in err
    assert list(fake.entries) == ["e1"]
    assert save_draft(files, "--entry-id", "e1") == 0
    assert capsys.readouterr().out.strip() == f"{SITE}/submit/e1"
    assert list(fake.entries) == ["e1"]
    assert save_draft(files, "--allow-duplicate") == 0
    assert list(fake.entries) == ["e1", "e2"]
