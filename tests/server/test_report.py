"""The PDF report and the table that the Finish screen downloads."""

import pypdfium2 as pdfium
import pytest

from dome_copilot.server import report
from dome_copilot.server.labels import FIELDS
from dome_copilot.server.services import NULL_TEXT, PATHS, Answer, RunInfo

PUBLICATION = {"title": "Sorting marbles with β-sheets", "doi": "10.1234/marbles.2025.7"}
RUN = RunInfo(
    provider="ollama",
    model="qwen3:8b",
    prompt_version="fake-2",
    warnings=({"code": "hidden_text", "message": "Some hidden text was left out."},),
    reviews=({"reason": "The depth is not stated.", "paths": ["optimization/config"]},),
)


def answers() -> list[Answer]:
    out = [
        Answer(
            path,
            f"Accuracy ≥ 0.9 ± 0.01 for {path}, by Müller",
            f"μ = 5 for {path}",
            3,
            0,
            path != "model/output",
        )
        for path in PATHS
    ]
    out[1] = Answer(PATHS[1], "Split\tby hand\nin two\r\nparts", "a quote", 2, edited=True)
    out[2] = Answer(PATHS[2], "=HYPERLINK(1)", "line one\nline two three", 4, 0, True)
    out[-1] = Answer(PATHS[-1], NULL_TEXT)
    return out


def pdf_text(data: bytes) -> str:
    document = pdfium.PdfDocument(data)
    try:
        return "\n".join(
            document[i].get_textpage().get_text_range() for i in range(len(document))
        )
    finally:
        document.close()


@pytest.fixture(scope="module")
def made() -> bytes:
    return report.pdf(answers(), PUBLICATION, RUN)


def test_the_report_is_a_pdf_that_holds_the_answers_and_their_quotes(made):
    assert made.startswith(b"%PDF")
    text = pdf_text(made)
    assert "Sorting marbles with β-sheets" in text
    assert "drafts written by a model" in text
    assert "10.1234/marbles.2025.7" in text
    assert "qwen3:8b" in text
    assert "Fields reported" in text
    assert "20 of 21" in text
    assert FIELDS["dataset/provenance"][0] in text
    assert "Accuracy ≥ 0.9 ± 0.01 for dataset/provenance, by Müller" in text
    assert "μ = 5 for dataset/provenance" in text
    assert "quote found in the paper" in text
    assert "Edited by a person" in text
    assert "The depth is not stated." in text
    assert "Some hidden text was left out." in text
    assert "Page 1 of" in text


def test_the_report_keeps_no_quote_of_an_edited_answer(made):
    assert "a quote" not in pdf_text(made)


def test_the_table_has_a_header_and_one_line_for_each_field():
    lines = report.table(answers()).splitlines()
    assert len(lines) == 22
    assert lines[0].split("\t") == list(report.TABLE_COLUMNS)
    assert lines[0] == "section\tfield\tquestion\tanswer\tquote\tpage\tquote found\tedited"
    rows = [line.split("\t") for line in lines[1:]]
    assert all(len(row) == 8 for row in rows)
    assert [f"{r[0]}/{r[1]}" for r in rows][:4] == [
        "Data/provenance",
        "Data/splits",
        "Data/redundancy",
        "Data/availability",
    ]
    assert rows[0][3:] == [
        "Accuracy ≥ 0.9 ± 0.01 for dataset/provenance, by Müller",
        "μ = 5 for dataset/provenance",
        "3",
        "yes",
        "no",
    ]


def test_the_table_keeps_each_value_on_one_line():
    rows = [line.split("\t") for line in report.table(answers()).splitlines()[1:]]
    assert rows[1][3:] == ["Split by hand in two parts", "", "", "no", "yes"]
    assert rows[2][4] == "line one line two three"
    assert rows[-1][3:] == [NULL_TEXT, "", "", "no", "no"]


def test_the_table_stops_a_spreadsheet_reading_a_formula():
    rows = [line.split("\t") for line in report.table(answers()).splitlines()[1:]]
    assert rows[2][3] == "'=HYPERLINK(1)"
