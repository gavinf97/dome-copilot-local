import json

import pytest

from dome_copilot import __version__
from dome_copilot.cli import main
from dome_copilot.core.fields import PATHS
from dome_copilot.entry import validate

from .fake_provider import FakeProvider, openai_reply, section_of
from .make_pdf import CANARY_SENTENCE, paper

KEY = "sk-cli-canary-0123456789"


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.strip() == f"dome-copilot {__version__}"


def test_no_command_shows_the_help(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "dome-copilot" in out
    assert all(name in out for name in ("run", "validate", "serve", "providers", "mcp"))


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.delenv("DOME_COPILOT_KEY", raising=False)
    (tmp_path / "paper.pdf").write_bytes(paper())
    (tmp_path / "supplement.pdf").write_bytes(paper())
    return tmp_path


def run(fake, folder, *more, supplements=()):
    return main(
        [
            "run",
            str(folder / "paper.pdf"),
            *supplements,
            "--base-url",
            f"{fake.url}/v1",
            "--model",
            "qwen3:8b",
            "--out",
            str(folder / "entry.json"),
            *more,
        ]
    )


def test_a_run_saves_the_entry_evidence_and_events(fake, files, capsys):
    code = run(
        fake,
        files,
        "--evidence",
        str(files / "evidence.json"),
        "--events",
        str(files / "events.ndjson"),
        supplements=[str(files / "supplement.pdf")],
    )
    assert code == 0
    entry = json.loads((files / "entry.json").read_text())
    validate(entry)
    assert entry["dataset"]["splits"] == "Split Counts: Train: 3000, Test: 1321"
    evidence = json.loads((files / "evidence.json").read_text())
    assert evidence["model"] == "qwen3:8b"
    assert evidence["host"] == "127.0.0.1"
    assert evidence["finished"] is True
    events = [json.loads(line) for line in (files / "events.ndjson").read_text().splitlines()]
    assert events[-1] == {"type": "done", "answers": len(PATHS)}
    err = capsys.readouterr().err
    assert "Reading the paper." in err
    assert f"Finished with {len(PATHS)} answers." in err
    assert f"Saved {files / 'entry.json'}." in err
    assert CANARY_SENTENCE not in err


def test_the_small_model_mode_and_thinking_can_be_chosen(fake, files):
    assert run(fake, files, "--mode", "small", "--thinking") == 0


def test_the_old_pipeline_option_still_works(fake, files):
    assert run(fake, files, "--pipeline", "1") == 0
    assert json.loads((files / "entry.json").read_text())["isAiGenerated"] is True
    assert not (files / "evidence.json").exists()


def test_the_key_comes_from_the_environment(fake, files, monkeypatch, capsys):
    monkeypatch.setenv("DOME_COPILOT_KEY", KEY)
    assert run(fake, files) == 0
    assert {r["headers"]["Authorization"] for r in fake.requests} == {f"Bearer {KEY}"}
    fake.requests.clear()
    monkeypatch.setenv("MY_MODEL_KEY", KEY + "x")
    assert run(fake, files, "--key-env", "MY_MODEL_KEY") == 0
    assert {r["headers"]["Authorization"] for r in fake.requests} == {f"Bearer {KEY}x"}
    assert KEY not in capsys.readouterr().err


def test_no_key_sends_none(fake, files):
    assert run(fake, files) == 0
    assert all("Authorization" not in r["headers"] for r in fake.requests)


@pytest.mark.parametrize("option", ["--key", "--api-key", "--k"])
def test_a_key_is_never_taken_on_the_command_line(fake, files, capsys, option):
    with pytest.raises(SystemExit) as caught:
        run(fake, files, option, KEY)
    assert caught.value.code == 2
    assert fake.requests == []


@pytest.mark.parametrize("name", ["NOT_SET_ANYWHERE", KEY])
def test_a_missing_key_variable_is_a_bad_request(fake, files, capsys, name):
    assert run(fake, files, "--key-env", name) == 2
    assert KEY not in capsys.readouterr().err
    assert fake.requests == []


def test_bad_requests_exit_2(fake, files, capsys):
    (files / "notes.pdf").write_text("not a pdf")
    base = ["run", "--base-url", fake.url, "--model", "m-1", "--out", str(files / "e.json")]
    assert main([*base, str(files / "missing.pdf")]) == 2
    assert main([*base, str(files / "notes.pdf")]) == 2
    assert "The paper is not a PDF." in capsys.readouterr().err
    assert main([*base, str(files / "paper.pdf"), "--out", str(files / "no" / "e.json")]) == 2
    insecure = ["run", str(files / "paper.pdf"), "--base-url", "http://api.example.org"]
    assert main([*insecure, "--model", "m-1"]) == 2
    assert "use https" in capsys.readouterr().err
    assert main([*base, str(files / "paper.pdf"), "--max-cost-usd", "-1"]) == 2
    assert fake.requests == []
    assert not (files / "e.json").exists()


def test_a_paper_without_machine_learning_exits_3(fake, files, capsys):
    gate = json.dumps({"isMachineLearning": False, "reason": "It is a survey."})

    def script(entry, _):
        if section_of(FakeProvider.task(entry)) is None:
            return 200, {"content-type": "application/json"}, openai_reply(gate)
        return None

    fake.script = script
    assert run(fake, files) == 3
    assert "no machine learning method" in capsys.readouterr().err
    assert not (files / "entry.json").exists()


@pytest.mark.parametrize("status", [401, 404, 503])
def test_a_provider_fault_exits_4(fake, files, capsys, status):
    fake.script = lambda *_: (status, {}, b'{"error": "invalid api key"}')
    assert run(fake, files) == 4
    assert "Stopped: " in capsys.readouterr().err
    assert not (files / "entry.json").exists()


def test_a_cancel_exits_130(fake, files, monkeypatch, capsys):
    async def interrupted(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr("dome_copilot.draft.draft", interrupted)
    assert run(fake, files) == 130
    assert "Cancelled" in capsys.readouterr().err
    assert not (files / "entry.json").exists()


def test_validate(fake, files, capsys):
    assert run(fake, files) == 0
    good = files / "entry.json"
    assert main(["validate", str(good)]) == 0
    assert "fits DOME schema v1.0.0" in capsys.readouterr().err
    entry = json.loads(good.read_text())
    del entry["optimization"]["algorithm"]
    entry["public"] = "yes"
    bad = files / "bad.json"
    bad.write_text(json.dumps(entry))
    assert main(["validate", str(bad)]) == 1
    err = capsys.readouterr().err
    assert "optimization/algorithm: missing" in err
    assert "public" in err
    (files / "list.json").write_text("[]")
    assert main(["validate", str(files / "list.json")]) == 1
    (files / "broken.json").write_text("{")
    assert main(["validate", str(files / "broken.json")]) == 2
    assert main(["validate", str(files / "missing.json")]) == 2


def test_mcp_starts_the_server(monkeypatch):
    from dome_copilot.mcp import server

    monkeypatch.setattr(server, "main", lambda: 7)
    assert main(["mcp"]) == 7


def test_serve_passes_its_options_on(monkeypatch, capsys):
    from dome_copilot import server

    seen = {}
    monkeypatch.setattr(server, "serve", lambda **given: seen.update(given))
    assert main(["serve", "--no-browser", "--port", "8799", "--host", "127.0.0.1"]) == 0
    assert seen == {"open_browser": False, "port": 8799, "host": "127.0.0.1", "demo": False}
    assert main(["serve", "--port", "70000"]) == 2
    assert "--port" in capsys.readouterr().err


def test_a_run_can_name_a_provider_from_the_list(fake, files, monkeypatch):
    base = ["run", str(files / "paper.pdf"), "--model", "m-1", "--out", str(files / "e.json")]
    assert main([*base, "--provider", "ollama", "--base-url", fake.url, "--mode", "small"]) == 0
    chats = [r for r in fake.requests if r["path"] == "/api/chat"]
    assert chats
    assert all("Authorization" not in r["headers"] for r in chats)
    assert json.loads((files / "e.json").read_text())["isAiGenerated"] is True
    fake.requests.clear()
    monkeypatch.setenv("DOME_COPILOT_KEY_LMSTUDIO", KEY)
    code = main(
        [*base, "--provider", "lmstudio", "--base-url", f"{fake.url}/v1", "--mode", "small"]
    )
    assert code == 0
    assert {r["headers"]["Authorization"] for r in fake.requests} == {f"Bearer {KEY}"}


def test_a_run_needs_a_provider_or_an_address(fake, files, capsys):
    base = ["run", str(files / "paper.pdf"), "--model", "m-1"]
    assert main(base) == 2
    assert "--provider or --base-url" in capsys.readouterr().err
    assert main([*base, "--provider", "nobody"]) == 2
    assert "pick one from the list" in capsys.readouterr().err
    assert main([*base, "--provider", "ollama", "--context-limit", "12"]) == 2
    assert fake.requests == []


def test_providers_list(capsys):
    assert main(["providers", "list"]) == 0
    out = capsys.readouterr().out
    assert "openai" in out
    assert "ollama" in out
    assert "an address you type" in out
    assert main(["providers", "list", "--local"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines
    assert all("openai " not in line for line in lines)
    assert any(line.startswith("ollama ") and "http://localhost:11434" in line for line in lines)


def test_providers_models_and_test(fake, capsys, monkeypatch):
    fake.ollama_models = ["gemma4", "m-1"]
    assert main(["providers", "models", "ollama", "--base-url", fake.url]) == 0
    assert capsys.readouterr().out.split() == ["gemma4", "m-1"]
    fake.models = [{"id": "m-1", "context_length": 32768}]
    monkeypatch.setenv("MY_KEY", KEY)
    command = ["providers", "test", "custom", "--model", "m-1", "--base-url", fake.url]
    assert main([*command, "--key-env", "MY_KEY"]) == 0
    err = capsys.readouterr().err
    assert "Connected" in err
    assert "32,768 tokens" in err
    assert KEY not in err
    assert fake.requests[-1]["headers"]["Authorization"] == f"Bearer {KEY}"
    fake.script = lambda *_: (401, {}, b'{"error": "bad api key"}')
    assert main(command) == 4
    assert main(["providers", "test", "nobody", "--model", "m-1"]) == 2
    assert main(["providers", "models", "zai"]) == 4
    assert "type the model name" in capsys.readouterr().err


def test_a_draft_with_no_quote_found_is_saved_and_exits_6(fake, files, capsys):
    item = {"value": "Label: content", "quote": "words copied from the paper", "page": 3}

    def script(entry, _):
        task = FakeProvider.task(entry)
        section = section_of(task)
        if section is None and "Fill every field." not in task:
            return None
        paths = [p for p in PATHS if section is None or p.startswith(f"{section}/")]
        return 200, {}, openai_reply(json.dumps({"answers": {p: item for p in paths}}))

    fake.script = script
    code = run(fake, files, "--evidence", str(files / "evidence.json"))
    assert code == 6
    err = capsys.readouterr().err
    assert "No answer has a quote that was found in the paper" in err
    assert err.count("No answer has a quote") == 1
    entry = json.loads((files / "entry.json").read_text())
    validate(entry)
    assert json.loads((files / "evidence.json").read_text())["finished"] is True


def test_a_draft_with_a_quote_found_exits_0(fake, files, capsys):
    assert run(fake, files) == 0
    assert "No answer has a quote" not in capsys.readouterr().err


def test_validate_counts_the_answers_and_the_quotes_found(fake, files, capsys):
    evidence = files / "evidence.json"
    assert run(fake, files, "--evidence", str(evidence)) == 0
    capsys.readouterr()
    assert main(["validate", str(files / "entry.json"), "--evidence", str(evidence)]) == 0
    err = capsys.readouterr().err
    assert "fits DOME schema v1.0.0" in err
    # The fake model answers two dataset fields, and the paper holds the quote of one.
    assert "2 of 21 fields answered, 1 quote found in the paper." in err
    found = json.loads(evidence.read_text())
    found["fields"]["dataset/splits"]["quoteVerified"] = False
    evidence.write_text(json.dumps(found))
    assert main(["validate", str(files / "entry.json"), "--evidence", str(evidence)]) == 0
    assert "2 of 21 fields answered, 0 quotes found in the paper." in capsys.readouterr().err
    assert main(["validate", str(files / "entry.json"), "--evidence", str(files / "no.json")]) == 2
    assert main(["validate", str(files / "entry.json")]) == 0
    assert "fields answered" not in capsys.readouterr().err


def test_the_tally_leaves_out_blank_answers():
    from dome_copilot.core.fields import NULL_TEXT
    from dome_copilot.entry import tally

    entry = {
        "dataset": {"provenance": "N=10", "splits": NULL_TEXT, "redundancy": " "},
        "model": {"output": "Classification", "duration": 3},
    }
    evidence = {
        "fields": {
            "dataset/provenance": {"quoteVerified": True},
            "dataset/splits": {"quoteVerified": True},
            "model/output": {"quoteVerified": "yes"},
        }
    }
    assert tally(entry, evidence) == (2, 1)
    assert tally(entry, {"fields": []}) == (2, 0)


def test_a_cut_prompt_exits_2_and_says_how_to_fix_it(fake, files, capsys):
    def script(entry, _):
        return 200, {}, openai_reply(fake.text_for(entry), prompt=2051)

    fake.script = script
    base = ["run", str(files / "paper.pdf"), "--model", "m-1", "--out", str(files / "e.json")]
    assert main([*base, "--provider", "ollama-v1", "--base-url", f"{fake.url}/v1"]) == 2
    err = capsys.readouterr().err
    assert "Stopped: The model read only 2,051 of about" in err
    assert "choose the ollama provider, which sets num_ctx for each paper." in err
    assert not (files / "e.json").exists()


# The publication: looked up from the identifier, never over the network in tests.

LOOKED_UP = {
    "title": "Sorting invented marbles with a random forest",
    "authors": "Ada Example; Bo Sample; Cy Third-Name",
    "journal": "Journal of Invented Marbles",
    "year": "2024",
    "doi": "10.5555/marble.2024.7",
    "pmid": "12345678",
    "pmcid": "PMC7654321",
    "source": "CrossRef",
}


@pytest.fixture
def lookups(monkeypatch):
    """Stands in for the public services. `asked` holds each identifier looked up."""
    from dome_copilot.sources import fulltext
    from dome_copilot.sources import resolve as lookup

    state = {"asked": [], "found": dict(LOOKED_UP), "text": None, "texts": []}

    def publication(identifier):
        state["asked"].append(identifier)
        found = state["found"]
        if isinstance(found, Exception):
            raise found
        return dict(found) if found else None

    def open_text(pmcid="", doi=""):
        state["texts"].append((pmcid, doi))
        return (state["text"], "Europe PMC") if state["text"] else (None, None)

    monkeypatch.setattr(lookup, "publication", publication)
    monkeypatch.setattr(fulltext, "open_text", open_text)
    return state


def run_paper(fake, folder, paper_given, *more):
    return main(
        [
            "run",
            paper_given,
            "--base-url",
            f"{fake.url}/v1",
            "--model",
            "m-1",
            "--out",
            str(folder / "entry.json"),
            "--evidence",
            str(folder / "evidence.json"),
            *more,
        ]
    )


def publication_of(folder):
    found = json.loads((folder / "entry.json").read_text())["publication"]
    return {k: v for k, v in found.items() if k != "tags"}


def test_a_pdf_with_an_id_fills_the_publication(fake, files, lookups, capsys):
    pdf = str(files / "paper.pdf")
    assert run_paper(fake, files, pdf, "--id", "10.5555/marble.2024.7") == 0
    assert lookups["asked"] == ["10.5555/marble.2024.7"]
    assert lookups["texts"] == []
    wanted = {k: v for k, v in LOOKED_UP.items() if k != "source"}
    assert publication_of(files) == wanted
    err = capsys.readouterr().err
    assert f"Found the paper: {LOOKED_UP['title']}" in err
    # The looked-up DOI is not in the invented paper, and the run says so.
    assert "Warning:" in err
    # The model is not asked for what was looked up.
    gate = FakeProvider.task(fake.requests[0])
    assert '"publication"' not in gate


def test_an_id_in_place_of_the_pdf_reads_the_open_text(fake, files, lookups, capsys):
    from .make_pdf import PAPER

    lookups["text"] = "\n".join(line for page in PAPER for line in page)
    assert run_paper(fake, files, "PMC7654321") == 0
    assert lookups["asked"] == ["PMC7654321"]
    assert lookups["texts"] == [("PMC7654321", "10.5555/marble.2024.7")]
    assert publication_of(files)["journal"] == "Journal of Invented Marbles"
    assert "Model m-1." in capsys.readouterr().err
    assert all(LOOKED_UP["title"] in json.dumps(r["body"]) for r in fake.requests)


def test_an_id_that_cannot_be_read_is_a_bad_request(fake, files, lookups, capsys):
    assert run_paper(fake, files, "PMC7654321") == 2
    assert "No open full text was found for PMC7654321, so add the PDF" in capsys.readouterr().err
    lookups["found"] = None
    assert run_paper(fake, files, "10.5555/nothing") == 2
    assert "No paper was found for this identifier" in capsys.readouterr().err
    assert run_paper(fake, files, str(files / "paper.pdf"), "--id", "not an id") == 2
    assert "--id takes a DOI" in capsys.readouterr().err
    assert main(["run", "--base-url", fake.url, "--model", "m-1"]) == 2
    assert "Give the PDF of the paper" in capsys.readouterr().err
    assert fake.requests == []
    assert not (files / "entry.json").exists()


@pytest.mark.parametrize("fault", [None, OSError("down")])
def test_a_failed_lookup_is_only_a_warning(fake, files, lookups, capsys, fault):
    lookups["found"] = fault
    pdf = str(files / "paper.pdf")
    assert run_paper(fake, files, pdf, "--id", "PMC7654321") == 0
    err = capsys.readouterr().err
    assert "Warning: The details of the paper could not be looked up" in err
    assert set(publication_of(files).values()) == {""}


def test_a_doi_printed_in_the_pdf_is_looked_up(fake, files, lookups, capsys):
    from .test_publication import GOOD, PDF, playing

    playing(fake, GOOD)
    (files / "printed.pdf").write_bytes(PDF)
    # The front page holds none of the quotes of the fake answers, so the run exits 6.
    assert run_paper(fake, files, str(files / "printed.pdf")) == 6
    assert lookups["asked"] == ["10.5555/marble.2024.7"]
    assert publication_of(files)["journal"] == "Journal of Invented Marbles"
    assert '"publication"' in FakeProvider.task(fake.requests[0])


def test_no_publication_looks_nothing_up(fake, files, lookups):
    from .test_publication import GOOD, PDF, playing

    playing(fake, GOOD)
    (files / "printed.pdf").write_bytes(PDF)
    command = [str(files / "printed.pdf"), "--id", "PMC7654321", "--no-publication"]
    assert run_paper(fake, files, *command) == 6
    assert lookups["asked"] == []
    assert set(publication_of(files).values()) == {""}
    assert '"publication"' not in FakeProvider.task(fake.requests[0])
