"""Settings never give a key back, and the Finish screen gets its files and its draft."""

import base64
import json

import pypdfium2 as pdfium
import pytest

from dome_copilot.server.services import NULL_TEXT, PATHS
from dome_copilot.server.settings import MemoryKeys, SettingsStore

from .conftest import make_client

KEY = "sk-test-0123456789abcdef"
TOKEN = "drs_" + "abcdefgh12345678" * 2 + "abcdefghijk"


def test_keys_and_the_token_are_never_returned(client, store):
    response = client.put(
        "/api/settings",
        json={
            "provider": "openai",
            "model": "gpt-5.1",
            "keys": {"openai": KEY},
            "registryToken": TOKEN,
            "registryUrl": "http://localhost:8080",
        },
    )
    assert response.status_code == 200, response.text
    for body in (response.text, client.get("/api/settings").text):
        assert KEY not in body
        assert TOKEN not in body
        data = json.loads(body)
        assert data["keysSet"] == ["openai"]
        assert data["registryTokenSet"] is True
        assert data["provider"] == "openai"
    assert KEY not in store.path.read_text()
    assert TOKEN not in store.path.read_text()
    # The stored key is used without the page sending it again.
    assert client.post("/api/models", json={"provider": "openai"}).json()["models"]


def test_an_empty_key_removes_it(client):
    client.put("/api/settings", json={"keys": {"openai": KEY}})
    data = client.put("/api/settings", json={"keys": {"openai": ""}}).json()
    assert data["keysSet"] == []
    response = client.post("/api/models", json={"provider": "openai"})
    assert response.status_code == 400


def test_settings_last_between_starts_without_the_keys(tmp_path):
    path = tmp_path / "settings.json"
    first = SettingsStore(path, MemoryKeys())
    first.update({"provider": "ollama", "model": "qwen3:8b", "keys": {"openai": KEY}})
    again = SettingsStore(path, MemoryKeys())
    assert again.public()["model"] == "qwen3:8b"
    assert again.public()["keysSet"] == []


def test_a_key_from_the_environment_is_used_and_not_shown(client, monkeypatch):
    monkeypatch.setenv("DOME_COPILOT_KEY_OPENAI", KEY)
    data = client.get("/api/settings")
    assert KEY not in data.text
    assert data.json()["keysSet"] == ["openai"]


@pytest.mark.parametrize(
    "body",
    [
        {"registryToken": "not-a-token"},
        {"keys": {"openai": "two words"}},
        {"keys": "sk-plain"},
        {"baseUrl": "ftp://example.org"},
        {"pipeline": "4"},
        {"mode": "medium"},
        {"noticeSeen": "yes"},
    ],
)
def test_bad_settings_are_refused_and_nothing_changes(client, body):
    before = client.get("/api/settings").json()
    response = client.put("/api/settings", json=body)
    assert response.status_code == 400
    assert client.get("/api/settings").json() == before


def test_probe_and_models(client):
    ok = client.post("/api/probe", json={"provider": "ollama", "model": "qwen3:8b"}).json()
    assert ok["ok"] is True
    assert ok["reachable"] is True
    refused = client.post(
        "/api/probe", json={"provider": "openai", "model": "gpt-5.1", "key": "wrong"}
    ).json()
    assert refused["ok"] is False
    assert refused["keyAccepted"] is False
    models = client.post("/api/models", json={"provider": "ollama"}).json()["models"]
    assert "qwen3:8b" in models
    unknown = client.post("/api/models", json={"provider": "nobody"})
    assert unknown.status_code == 400


def test_resolve_refuses_what_is_not_an_identifier(client):
    response = client.post("/api/resolve", json={"identifier": "hello"})
    assert response.status_code == 400
    assert "DOI" in response.json()["detail"]


def answers(edited: str = "") -> list[dict]:
    out = []
    for path in PATHS:
        out.append(
            {
                "path": path,
                "value": "Edited by me" if path == edited else f"Answer for {path}",
                "quote": f"quote for {path}",
                "page": 2,
                "document": 0,
                "quoteVerified": path != "model/output",
                "edited": path == edited,
            }
        )
    out[-1] |= {"value": NULL_TEXT, "quote": None, "page": None, "quoteVerified": False}
    return out


FINISH = {
    "publication": {"title": "Sorting marbles", "doi": "10.1234/marbles.2025.7"},
    "run": {"provider": "ollama", "model": "qwen3:8b", "promptVersion": "fake-2"},
}


def test_export_gives_the_document_evidence_report_and_table(client):
    body = FINISH | {"answers": answers(edited="dataset/splits")}
    data = client.post("/api/export", json=body).json()
    entry = data["entry"]
    assert entry["isAiGenerated"] is True
    assert entry["x-dome-schema-version"] == "1.0.0"
    assert entry["dataset"]["splits"] == "Edited by me"
    assert entry["publication"]["doi"] == "10.1234/marbles.2025.7"
    assert sum(len(entry[s]) for s in ("dataset", "optimization", "model", "evaluation")) == 21
    splits = data["evidence"]["fields"]["dataset/splits"]
    assert splits["edited"] is True
    assert splits["quote"] is None
    assert data["evidence"]["fields"]["model/output"]["quoteVerified"] is False
    report = base64.b64decode(data["report"], validate=True)
    assert report.startswith(b"%PDF")
    document = pdfium.PdfDocument(report)
    text = "".join(document[i].get_textpage().get_text_range() for i in range(len(document)))
    document.close()
    assert "Sorting marbles" in text
    assert "20 of 21" in text
    assert len(data["table"].splitlines()) == 22
    assert data["files"] == {
        "entry": "dome-10-1234-marbles-2025-7.json",
        "report": "dome-10-1234-marbles-2025-7-report.pdf",
        "table": "dome-10-1234-marbles-2025-7.tsv",
    }


@pytest.mark.parametrize(
    "bad",
    [
        [{"path": "dataset/extra", "value": "x"}],
        [{"path": "dataset/splits", "value": "x"}, {"path": "dataset/splits", "value": "y"}],
        [{"path": "dataset/splits", "value": 3}],
        [{"path": "dataset/splits", "value": "x", "page": "two"}],
        "not a list",
    ],
)
def test_export_refuses_answers_that_do_not_fit(client, bad):
    response = client.post("/api/export", json=FINISH | {"answers": bad})
    assert response.status_code == 400


def test_registry_needs_an_address_and_a_token(client):
    response = client.post("/api/registry/test", json={})
    assert response.status_code == 400
    assert "address" in response.json()["detail"]
    client.put("/api/settings", json={"registryUrl": "http://localhost:8080"})
    response = client.post("/api/registry/test", json={})
    assert response.status_code == 400
    assert "token" in response.json()["detail"]


def test_registry_test_and_save(client, services):
    client.put(
        "/api/settings", json={"registryUrl": "http://localhost:8080/", "registryToken": TOKEN}
    )
    check = client.post("/api/registry/test", json={})
    assert check.json()["ok"] is True
    assert check.json()["tokenUrl"] == "http://localhost:8080/account#tokens"
    assert TOKEN not in check.text
    saved = client.post("/api/registry/save", json=FINISH | {"answers": answers()})
    assert saved.status_code == 200, saved.text
    assert saved.json()["url"] == "http://localhost:8080/submit/demo-1"
    assert len(services.saved[0]["answers"]) == 21


def test_saving_again_with_the_id_fills_the_same_draft(client, services):
    client.put(
        "/api/settings", json={"registryUrl": "http://localhost:8080/", "registryToken": TOKEN}
    )
    first = client.post("/api/registry/save", json=FINISH | {"answers": answers()}).json()
    again = client.post(
        "/api/registry/save", json=FINISH | {"answers": answers(), "entryId": first["id"]}
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == first["id"]
    assert len(services.saved) == 1
    bad = client.post("/api/registry/save", json=FINISH | {"answers": answers(), "entryId": "a/b"})
    assert bad.status_code == 400


def test_an_error_after_the_draft_was_made_carries_its_id(client, services):
    from dome_copilot.server.services import ServiceError

    async def refuse(*args, **given):
        raise ServiceError("The Registry could not use the answers.", 400, entry_id="made-1")

    services.registry_save = refuse
    client.put(
        "/api/settings", json={"registryUrl": "http://localhost:8080/", "registryToken": TOKEN}
    )
    response = client.post("/api/registry/save", json=FINISH | {"answers": answers()})
    assert response.status_code == 400
    assert response.json() == {"detail": "The Registry could not use the answers.", "id": "made-1"}


def test_a_large_json_body_is_refused(client):
    response = client.post(
        "/api/export",
        content=b"{" + b" " * (3 * 1024 * 1024) + b"}",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413


def test_settings_store_keeps_only_plain_settings_on_disk(tmp_path):
    with make_client(settings=SettingsStore(tmp_path / "s.json", MemoryKeys())) as c:
        c.put("/api/settings", json={"keys": {"anthropic": KEY}, "model": "m"})
    saved = json.loads((tmp_path / "s.json").read_text())
    assert saved == {"model": "m"}


@pytest.mark.parametrize(
    "token", ["drs_abcdefgh12345678", "drs_" + "a" * 44, "drs_" + "a" * 42 + "!"]
)
def test_a_token_in_another_form_is_refused_as_the_registry_would(tmp_path, token):
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    with pytest.raises(Exception, match="drs_ or dome_ and 43"):
        store.update({"registryToken": token})
    assert store.registry_token() == ""


def test_a_locked_keyring_refuses_the_token_and_changes_nothing(tmp_path):
    from dome_copilot.server.settings import BadSettings, KeyringKeys

    class Locked:
        def get_password(self, service, username):
            return None

        def set_password(self, service, username, password):
            raise RuntimeError("locked " + password)

        def delete_password(self, service, username):
            raise RuntimeError("nothing there")

    store = SettingsStore(tmp_path / "settings.json", KeyringKeys(Locked()))
    with pytest.raises(BadSettings) as caught:
        store.update({"model": "qwen3:8b", "registryToken": TOKEN})
    assert "unlock it or set DOME_COPILOT_REGISTRY_TOKEN" in caught.value.message
    assert TOKEN not in caught.value.message
    assert store.public()["model"] != "qwen3:8b"
    assert not store.path.exists()


def test_a_locked_keyring_gives_the_page_a_400_not_a_500(store):
    def refuse(name, value):
        raise OSError("locked")

    store.keys.set = refuse
    with make_client(None, store) as client:
        response = client.put("/api/settings", json={"registryToken": TOKEN})
    assert response.status_code == 400
    assert "unlock" in response.json()["detail"]


def test_saving_without_a_title_or_identifier_asks_for_the_title(client):
    client.put(
        "/api/settings", json={"registryUrl": "http://localhost:8080/", "registryToken": TOKEN}
    )
    body = FINISH | {"answers": answers(), "publication": {"title": "", "doi": ""}}
    response = client.post("/api/registry/save", json=body)
    assert response.status_code == 400
    assert "Add the title" in response.json()["detail"]
    assert "found no paper" not in response.json()["detail"]


def test_the_finish_screen_shows_the_paper_for_editing(client):
    page = client.get("/use").text
    for field in ("title", "doi", "pmid", "pmcid"):
        assert f'id="pub-{field}"' in page
    script = client.get("/static/app.js").text
    another = script.split("function anotherPaper() {", 1)[1].split("}", 1)[0]
    assert "state.resolved = null" in another
    assert "Object.assign(foundPublication(), state.edits)" in script


def test_the_finish_screen_offers_the_entry_the_report_and_the_table(client):
    page = client.get("/use").text
    script = client.get("/static/app.js").text
    for button in ("download-entry", "download-report", "download-table"):
        assert f'id="{button}"' in page
        assert f"$('{button}')" in script
    assert "Download report (PDF)" in page
    assert "Download table (TSV)" in page
    assert "download-evidence" not in page + script
    assert "application/pdf" in script


def test_the_token_guide_is_for_the_current_registry_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("DOME_COPILOT_REGISTRY_KIND", raising=False)
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    assert store.public()["registryKind"] == "v1"


@pytest.mark.parametrize(
    ("value", "kind"), [("v3", "v3"), (" V3 ", "v3"), ("v1", "v1"), ("x", "v1")]
)
def test_the_token_guide_can_be_switched_to_v3(tmp_path, monkeypatch, value, kind):
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_KIND", value)
    store = SettingsStore(tmp_path / "settings.json", MemoryKeys())
    assert store.public()["registryKind"] == kind


def test_another_paper_and_forgetting_the_keys_take_the_draft_away(client):
    script = client.get("/static/app.js").text
    another = script.split("function anotherPaper() {", 1)[1].split("\n  }\n", 1)[0]
    # A draft on the page is not thrown away without a yes.
    assert "hasDraft() && !window.confirm(" in another
    assert "dropDraft();" in another
    drop = script.split("function dropDraft() {", 1)[1].split("\n  }\n", 1)[0]
    assert "sessionStorage.removeItem(SAVED)" in drop
    assert "state.answers = {}" in drop
    forget = script.split("async function forget() {", 1)[1].split("\n  }\n", 1)[0]
    assert "dropDraft();" in forget
    assert "sessionStorage.removeItem(DRAFTS)" in forget


def test_the_section_letters_of_the_draft_are_white_on_orange(client):
    css = client.get("/static/app.css").text
    rule = css.split(".section-head .letter {", 1)[1].split("}", 1)[0]
    assert "color: var(--dome-surface)" in rule
    assert "background: var(--dome-orange)" in rule
