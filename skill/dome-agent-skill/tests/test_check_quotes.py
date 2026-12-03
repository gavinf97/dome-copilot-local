import json
from pathlib import Path

import check_quotes
import dome_textutil
import pytest
from conftest import output, read_json, write_json

EXPECTED_PAGES = {
    "dataset/provenance": 1,
    "dataset/redundancy": 1,
    "dataset/splits": 2,
    "optimization/features": 2,
    "model/interpretability": 3,
    "evaluation/comparison": 3,
}


def test_every_example_quote_is_found(answers_path, paper_text, capsys):
    assert check_quotes.main([str(answers_path), "--text", str(paper_text)]) == 0
    report = output(capsys)
    assert report["ok"] is True
    assert report["found"] == 16
    assert {r["status"] for r in report["results"]} == {"found", "no_quote_needed"}


def test_write_fills_the_page_of_each_quote(answers_path, paper_text, capsys):
    data = read_json(answers_path)
    for answer in data["answers"].values():
        answer.pop("page", None)
    write_json(answers_path, data)
    assert check_quotes.main([str(answers_path), "--text", str(paper_text), "--write"]) == 0
    capsys.readouterr()
    written = read_json(answers_path)["answers"]
    for path, page in EXPECTED_PAGES.items():
        assert written[path]["page"] == page
        assert written[path]["document"] == "example_paper.txt"


def test_a_changed_word_is_not_found(answers_path, paper_text, capsys):
    data = read_json(answers_path)
    data["answers"]["evaluation/measure"]["quote"] = "We report AUROC, MCC, accuracy and F1-score."
    write_json(answers_path, data)
    assert check_quotes.main([str(answers_path), "--text", str(paper_text)]) == 1
    report = output(capsys)
    assert report["ok"] is False
    bad = [r for r in report["results"] if r["status"] == "not_found"]
    assert [r["path"] for r in bad] == ["evaluation/measure"]


def test_an_answer_without_a_quote_fails(answers_path, paper_text, capsys):
    data = read_json(answers_path)
    del data["answers"]["model/output"]["quote"]
    write_json(answers_path, data)
    assert check_quotes.main([str(answers_path), "--text", str(paper_text)]) == 1
    report = output(capsys)
    assert any(r["path"] == "model/output" and r["status"] == "no_quote" for r in report["results"])


def test_extra_quotes_are_checked(answers_path, paper_text, capsys):
    data = read_json(answers_path)
    data["answers"]["model/duration"]["extra_quotes"] = ["This sentence is not in the paper at all."]
    write_json(answers_path, data)
    assert check_quotes.main([str(answers_path), "--text", str(paper_text)]) == 1
    report = output(capsys)
    assert any(r.get("which") == "extra_quotes[0]" and r["status"] == "not_found" for r in report["results"])


def test_a_short_quote_is_refused(answers_path, paper_text, capsys):
    data = read_json(answers_path)
    data["answers"]["model/output"]["quote"] = "binding"
    write_json(answers_path, data)
    assert check_quotes.main([str(answers_path), "--text", str(paper_text)]) == 1
    assert any(r["status"] == "too_short" for r in output(capsys)["results"])


def test_quotes_are_found_in_supplementary_and_external_texts(answers_path, paper_text, tmp_path, capsys):
    supp = tmp_path / "supp1.txt"
    supp.write_text("--- Page 1 ---\nTable S2 lists the Gini importance of all\n66 features.\n", encoding="utf-8")
    external = tmp_path / "external-repo.json"
    external.write_text(json.dumps({"type": "github", "metadata": {"license": "MIT"},
                                    "readme_excerpt": "BindPredict is released under\nthe MIT licence."}))
    data = read_json(answers_path)
    data["answers"]["model/interpretability"].update(
        source="supplementary:supp1.pdf", quote="Table S2 lists the Gini importance of all 66 features.", page=None)
    data["answers"]["model/availability"].update(
        source="external:https://github.com/example-org/bindpredict", quote="BindPredict is released under the MIT licence.")
    write_json(answers_path, data)
    code = check_quotes.main([str(answers_path), "--text", str(paper_text), "--text", str(supp),
                              "--text", str(external), "--write"])
    report = output(capsys)
    assert code == 0, report
    written = read_json(answers_path)["answers"]
    assert written["model/interpretability"]["document"] == "supp1.txt"
    assert written["model/availability"]["document"] == "external-repo.json"


def test_a_sentence_over_a_page_end_is_found():
    pages = [
        "Results\nThe final model was trained on all\nfolds of the data\nJournal of Examples 2026, volume 1",
        "Header 2\ncombined, with early stopping on the validation loss.\nMore text.",
    ]
    finder = dome_textutil.QuoteFinder([pages])
    where = finder.find("trained on all folds of the data combined, with early stopping", 0, None)
    assert where == (0, 1)


def test_fold_ignores_layout_but_keeps_words():
    fold = dome_textutil.fold
    assert fold("\ufb01ne \u201cquoted\u201d iden-\ntity") == fold('fine "quoted" identity')
    assert fold("a -5 change") != fold("a 5 change")


def test_bundled_copy_matches_the_package_when_installed():
    package = pytest.importorskip("dome_copilot.core.textutil")
    samples = ["\ufb01ne \u201cquoted\u201d iden-\ntity", "p < 0.05 \u2013 MCC\u00ad=0.4"]
    for text in samples:
        assert package.fold(text) == dome_textutil.fold(text)
        assert package.clean(text) == dome_textutil.clean(text)
    assert package.MIN_QUOTE == dome_textutil.MIN_QUOTE


def test_unreadable_input_exits_2(tmp_path, capsys):
    missing = tmp_path / "nothing.json"
    assert check_quotes.main([str(missing), "--text", str(Path(__file__))]) == 2
    assert output(capsys)["ok"] is False
