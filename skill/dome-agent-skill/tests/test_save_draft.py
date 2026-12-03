import pytest
import save_draft
from conftest import output, read_json, write_json
from dome_common import NULL_TEXT, PATHS

TOKEN = "drs_" + "a" * 43


@pytest.fixture(autouse=True)
def no_settings(monkeypatch):
    for name in save_draft.URL_NAMES + save_draft.TOKEN_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def env(monkeypatch, registry):
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_URL", registry.url)
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_TOKEN", TOKEN)
    return registry


def test_dry_run_prints_the_requests_and_sends_nothing(env, answers_path, capsys):
    assert save_draft.main([str(answers_path), "--dry-run"]) == 0
    report = output(capsys)
    assert env.requests == []
    assert report["sent"] is False and report["submits"] is False
    steps = [(r["step"], r["method"], r["url"].removeprefix(env.url)) for r in report["requests"]]
    assert steps == [
        ("resolve", "POST", "/api/resolve"),
        ("create", "POST", "/api/entries"),
        ("read", "GET", "/api/entries/<id from the create step>/working"),
        ("save", "PATCH", "/api/entries/<id from the create step>/working"),
    ]
    assert TOKEN not in capsys.readouterr().out + str(report)
    assert report["requests"][0]["body"] == {"identifier": "10.1093/bioinformatics/example000"}
    answers = report["requests"][3]["body"]["answers"]
    assert [a["path"] for a in answers] == list(PATHS)
    assert all(a["source"] == "agent_skill" for a in answers)
    by_path = {a["path"]: a for a in answers}
    assert by_path["dataset/splits"]["page"] == 2 and "quote" in by_path["dataset/splits"]
    assert by_path["optimization/meta"] == {"path": "optimization/meta", "value": NULL_TEXT, "source": "agent_skill"}
    assert not any("accepted" in a for a in answers)


def test_dry_run_needs_no_settings(answers_path, capsys):
    assert save_draft.main([str(answers_path), "--dry-run", "--entry-id", "xyz"]) == 0
    report = output(capsys)
    assert [r["step"] for r in report["requests"]] == ["read", "save"]
    assert report["requests"][0]["url"] == "<DOME_COPILOT_REGISTRY_URL>/api/entries/xyz/working"


def test_the_older_names_still_work_and_the_app_names_come_first(monkeypatch, registry):
    monkeypatch.setenv("DOME_REGISTRY_URL", registry.url)
    monkeypatch.setenv("DOME_REGISTRY_TOKEN", TOKEN)
    assert save_draft.setting(save_draft.URL_NAMES) == registry.url
    assert save_draft.setting(save_draft.TOKEN_NAMES) == TOKEN
    monkeypatch.setenv("DOME_COPILOT_REGISTRY_URL", "https://registry.dome-ml.org")
    assert save_draft.setting(save_draft.URL_NAMES) == "https://registry.dome-ml.org"


def test_saves_a_draft_through_the_four_steps(env, answers_path, capsys):
    assert save_draft.main([str(answers_path)]) == 0
    report = output(capsys)
    assert env.calls() == [
        ("POST", "/api/resolve"),
        ("POST", "/api/entries"),
        ("GET", "/api/entries/abc123/working"),
        ("PATCH", "/api/entries/abc123/working"),
    ]
    assert all(r["headers"]["Authorization"] == f"Bearer {TOKEN}" for r in env.requests)
    create = env.requests[1]["body"]
    assert create["identifier"] == "10.1093/bioinformatics/example000"
    assert create["publication"]["tags"][0] == "protein-ligand binding"
    patch = env.requests[3]["body"]
    assert patch["rev"] == 4
    assert len(patch["answers"]) == 21
    assert {a["source"] for a in patch["answers"]} == {"agent_skill"}
    first = patch["answers"][0]
    assert first["path"] == "dataset/provenance" and first["page"] == 1
    assert first["quote"].startswith("Protein-ligand binding residue annotations")
    assert report["ok"] is True and report["submits"] is False
    assert report["link"] == f"{env.url}/submit/abc123"
    assert not any(path.endswith("/submit") for _, path in env.calls())


def test_answers_a_person_wrote_or_accepted_are_left_alone(env, answers_path, capsys):
    env.working["content"]["model"]["output"] = "Written by a person."
    env.working["provenance"]["model/output"] = {"source": "manual", "accepted": True}
    env.working["content"]["model"]["duration"] = "Drafted earlier."
    env.working["provenance"]["model/duration"] = {"source": "agent_skill", "accepted": False}
    env.working["content"]["model"]["availability"] = "Drafted and accepted."
    env.working["provenance"]["model/availability"] = {"source": "copilot", "accepted": True}
    env.working["content"]["model"]["interpretability"] = "Drafted, then changed by a person."
    env.working["provenance"]["model/interpretability"] = {"source": "agent_skill", "accepted": False, "edited": True}
    assert save_draft.main([str(answers_path), "--entry-id", "abc123"]) == 0
    report = output(capsys)
    assert env.calls() == [("GET", "/api/entries/abc123/working"), ("PATCH", "/api/entries/abc123/working")]
    sent = [a["path"] for a in env.requests[1]["body"]["answers"]]
    assert "model/output" not in sent and "model/availability" not in sent and "model/duration" in sent
    assert "model/interpretability" not in sent
    assert report["kept_person_answers"] == ["model/interpretability", "model/output", "model/availability"]
    assert env.requests[1]["body"]["publication"]["tags"]


def test_stops_when_the_paper_already_has_an_entry(env, answers_path, capsys):
    env.set("POST", "/api/resolve", 200, {"duplicates": [{"id": "old1", "title": "BindPredict"}]})
    assert save_draft.main([str(answers_path)]) == 3
    report = output(capsys)
    assert report["duplicates"] == [{"id": "old1", "title": "BindPredict"}]
    assert env.calls() == [("POST", "/api/resolve")]


def test_a_duplicate_can_be_allowed(env, answers_path, capsys):
    env.set("POST", "/api/resolve", 200, {"duplicates": [{"id": "old1", "title": "BindPredict"}]})
    assert save_draft.main([str(answers_path), "--allow-duplicate"]) == 0
    assert output(capsys)["ok"] is True


def test_an_unknown_paper_is_created_from_its_details(env, answers_path, capsys):
    env.set("POST", "/api/resolve", 422, {"statusCode": 422, "message": "We found no paper for this identifier."})
    assert save_draft.main([str(answers_path)]) == 0
    capsys.readouterr()
    create = env.requests[1]["body"]
    assert "identifier" not in create
    assert create["publication"]["title"].startswith("BindPredict")


@pytest.mark.parametrize(
    "status, body, headers, words",
    [
        (401, {"message": "This API token is not valid."}, {}, "make a new one on your account page"),
        (403, {"message": "An API token can only read and edit your own drafts."}, {}, "only create and fill your own drafts"),
        (409, {"message": "Someone else changed this entry first.", "current": {"rev": 7}}, {}, "open it on the website"),
        (429, {"message": "Too Many Requests"}, {"Retry-After": "30"}, "wait 30 seconds"),
    ],
)
def test_refusals_give_a_clear_message(env, answers_path, capsys, status, body, headers, words):
    env.set("PATCH", "/api/entries/abc123/working", status, {"statusCode": status, **body}, headers)
    assert save_draft.main([str(answers_path)]) == 1
    report = output(capsys)
    assert report["ok"] is False and report["status"] == status
    assert words in report["error"]
    if status == 409:
        assert report["current"] == {"rev": 7}


def test_problems_from_the_registry_are_shown(env, answers_path, capsys):
    problems = [{"path": "model/output", "message": "A person wrote or accepted this answer."}]
    env.set("PATCH", "/api/entries/abc123/working", 422, {"statusCode": 422, "message": "Some answers could not be saved.", "problems": problems})
    assert save_draft.main([str(answers_path)]) == 1
    report = output(capsys)
    assert report["problems"] == problems
    assert "Some answers could not be saved." in report["error"]


def test_a_redirect_is_not_followed(env, answers_path, capsys):
    env.set("POST", "/api/resolve", 301, {}, {"Location": "https://example.org/api/resolve"})
    assert save_draft.main([str(answers_path)]) == 1
    assert "https://example.org/api/resolve" in output(capsys)["error"]
    assert env.calls() == [("POST", "/api/resolve")]


def test_needs_a_registry_token(monkeypatch, registry, answers_path, capsys):
    monkeypatch.setenv("DOME_REGISTRY_URL", registry.url)
    monkeypatch.setenv("DOME_REGISTRY_TOKEN", "eyJhbGciOi.not-a-registry-token")
    assert save_draft.main([str(answers_path)]) == 2
    assert "drs_" in output(capsys)["error"]
    assert registry.requests == []


@pytest.mark.parametrize(
    "url, ok",
    [
        ("https://registry.dome-ml.org", True),
        ("https://registry.dome-ml.org/api/", True),
        ("http://localhost:8180", True),
        ("http://192.168.1.20", True),
        ("http://[::1]:8180", True),
        ("http://registry.dome-ml.org", False),
        ("http://169.254.169.254", False),
        ("https://169.254.169.254", False),
        ("http://[::ffff:169.254.169.254]", False),
        ("http://[fe80::1]", False),
        ("http://3627734734", False),
        ("http://0x08080808", False),
        ("ftp://registry.dome-ml.org", False),
        ("https://user:pw@registry.dome-ml.org", False),
    ],
)
def test_registry_address_rules(url, ok):
    if ok:
        assert not save_draft.site_url(url).endswith("/api")
    else:
        with pytest.raises(save_draft.SettingsError):
            save_draft.site_url(url)


@pytest.mark.parametrize(
    "origin, person",
    [
        ({"source": "agent_skill"}, False),
        ({"source": "copilot", "accepted": False, "edited": False}, False),
        ({"source": "agent_skill", "accepted": True}, True),
        ({"source": "copilot", "edited": True}, True),
        ({"source": "manual"}, True),
        ({}, True),
    ],
)
def test_written_by_person(origin, person):
    working = {"content": {"model": {"output": "Some text."}}, "provenance": {"model/output": origin}}
    assert save_draft.written_by_person(working, "model/output") is person


def test_an_empty_answer_is_never_a_person_answer():
    working = {"content": {"model": {"output": "  "}}, "provenance": {"model/output": {"source": "manual"}}}
    assert save_draft.written_by_person(working, "model/output") is False


def test_an_invalid_answers_file_is_not_sent(env, answers_path, capsys):
    data = read_json(answers_path)
    del data["answers"]["model/output"]
    write_json(answers_path, data)
    assert save_draft.main([str(answers_path)]) == 2
    assert output(capsys)["problems"]
    assert env.requests == []
