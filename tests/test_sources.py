"""The paper's details and open text, with every public service played by a stub. No network."""

import asyncio
import io
import json
import zipfile

import httpx
import pytest

from dome_copilot.core.textutil import QuoteFinder
from dome_copilot.server.services import ServiceError
from dome_copilot.server.wiring import RealServices
from dome_copilot.sources import fulltext, http, openaccess
from dome_copilot.sources import resolve as lookup

ARTICLE = (
    "<article><front><title>A paper</title></front><body><p>Random forest.</p></body></article>"
)


class Services:
    """Answers each GET by the start of its address. An address not listed is a 404."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []
        self.hosts = []

    def __call__(self, url, *, params=None, timeout=10.0, limit=http.MAX_BYTES, hosts=None):
        self.asked.append(url)
        self.hosts.append(hosts)
        for start, answer in self.answers.items():
            if url.startswith(start):
                if isinstance(answer, Exception):
                    raise answer
                status, body = answer
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                return http.Fetched(status, data)
        return http.Fetched(404, b"")


def stub(monkeypatch, answers):
    found = Services(answers)
    monkeypatch.setattr(lookup, "get", found)
    monkeypatch.setattr(fulltext, "get", found)
    monkeypatch.setattr(openaccess, "get", found)
    return found


EPMC = {
    "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv": (
        200,
        {"records": [{"pmid": "123456", "pmcid": "PMC7654321"}]},
    ),
    "https://api.crossref.org/works/10.1000/known": (
        200,
        {
            "message": {
                "title": ["A paper"],
                "author": [{"family": "Lovelace", "given": "Ada"}],
                "container-title": ["Journal of Tests"],
                "published-print": {"date-parts": [[2024, 1]]},
            }
        },
    ),
    "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7654321/fullTextXML": (
        200,
        ARTICLE.encode(),
    ),
}


def test_identifiers_are_read_from_messy_input():
    assert lookup.clean_and_extract_doi("https://doi.org/10.1000/known.") == "10.1000/known"
    assert lookup.extract_pmcid("see pmc123 here") == "PMC123"
    assert lookup.extract_pmid("https://pubmed.ncbi.nlm.nih.gov/123456/") == "123456"
    assert lookup.arxiv_id("10.48550/arXiv.2401.00001") == "2401.00001"


def test_a_doi_resolves_through_crossref_with_the_ids_of_pmc(monkeypatch):
    stub(monkeypatch, EPMC)
    found = lookup.resolve("10.1000/known")
    assert found == {
        "title": "A paper",
        "authors": "Lovelace Ada",
        "journal": "Journal of Tests",
        "year": "2024",
        "pmid": "123456",
        "pmcid": "PMC7654321",
        "doi": "10.1000/known",
        "source": "CrossRef",
    }


def test_nothing_found_is_an_error_and_a_fault_is_not_raised(monkeypatch):
    stub(monkeypatch, {"https://api.crossref.org": httpx.ConnectError("down")})
    assert "error" in lookup.resolve("10.1000/unknown")
    assert "error" in lookup.resolve("no identifier here", webpage=False)


def test_the_publication_of_an_identifier_has_the_schema_fields(monkeypatch):
    stub(monkeypatch, EPMC)
    found = lookup.publication("  10.1000/known ")
    assert found is not None
    assert tuple(found) == (*lookup.PUBLICATION_FIELDS, "source")
    assert (found["journal"], found["pmcid"], found["source"]) == (
        "Journal of Tests",
        "PMC7654321",
        "CrossRef",
    )
    assert lookup.publication("a title, not an identifier") is None
    stub(monkeypatch, {"https://api.crossref.org": httpx.ConnectError("down")})
    assert lookup.publication("10.1000/unknown") is None


def test_open_text_comes_from_europe_pmc(monkeypatch):
    stub(monkeypatch, EPMC)
    text, source = fulltext.open_text("PMC7654321", "10.1000/known")
    assert "Random forest." in text
    assert "<" not in text
    assert source == "Europe PMC"
    assert fulltext.open_text("", "10.1000/known") == (None, None)


def test_fetch_saves_the_text_and_only_small_documents(monkeypatch, tmp_path):
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("methods.pdf", b"%PDF-1.7 methods")
        archive.writestr("../../escape.txt", b"kept in the folder")
        archive.writestr("data.csv", b"a,b")
        archive.writestr("figure.svg", b"<svg/>")
    answers = dict(EPMC)
    answers["https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7654321/supplementaryFiles"] = (
        200,
        package.getvalue(),
    )
    stub(monkeypatch, answers)
    found = fulltext.fetch(str(tmp_path), pmcid="PMC7654321")
    assert found["source"] == "EuropePMC"
    assert found["needs_manual_upload"] is False
    assert sorted(p.split("/")[-1] for p in found["supplementary"]) == ["escape.txt", "methods.pdf"]
    assert all(str(tmp_path) in p for p in found["supplementary"])
    assert {s["name"] for s in found["skipped_supplementary"]} == {"data.csv", "figure.svg"}
    assert not (tmp_path.parent / "escape.txt").exists()


def test_fetch_without_text_asks_for_the_pdf(monkeypatch, tmp_path):
    stub(monkeypatch, {})
    found = fulltext.fetch(str(tmp_path), doi="10.1000/closed")
    assert found["main_text"] is None
    assert found["needs_manual_upload"] is True


def test_the_page_finds_a_paper_and_its_open_text(monkeypatch):
    services = stub(monkeypatch, EPMC)
    found = asyncio.run(RealServices().resolve("10.1000/known"))
    assert found.publication["pmcid"] == "PMC7654321"
    assert found.publication["journal"] == "Journal of Tests"
    assert "Random forest." in found.text
    assert found.source == "Europe PMC"
    # An identifier is looked up, never a web page.
    assert all("doi.org/10" not in url for url in services.asked)


@pytest.mark.parametrize("given", ["https://example.org/paper", "drop table", "10.1/x y"])
def test_the_page_takes_only_an_identifier(monkeypatch, given):
    services = stub(monkeypatch, EPMC)
    with pytest.raises(ServiceError, match="DOI, a PMID or a PMCID"):
        asyncio.run(RealServices().resolve(given))
    assert services.asked == []


def test_the_page_says_when_nothing_is_found(monkeypatch):
    stub(monkeypatch, {})
    with pytest.raises(ServiceError, match="No paper was found") as raised:
        asyncio.run(RealServices().resolve("PMC1"))
    assert raised.value.status == 404


def test_escaped_characters_in_the_xml_become_the_characters_of_the_paper():
    xml = (
        "<article><body><p>Accuracy rose (p &lt; 0.05) and recall stayed &gt;= 0.9 for "
        "&quot;held out&quot; data in R&amp;D, tested by O&apos;Brien &#x3b1;.</p>"
        "<p>&lt;tag&gt; is text here.</p></body></article>"
    )
    text = fulltext.strip_xml_tags(xml)
    assert "p < 0.05" in text
    assert ">= 0.9" in text
    assert '"held out"' in text
    assert "R&D" in text
    assert "O'Brien" in text
    assert "\u03b1" in text
    assert "<tag> is text here." in text
    assert "&lt;" not in text
    assert "&gt;" not in text
    finder = QuoteFinder([[text]])
    assert finder.find("Accuracy rose (p < 0.05) and recall stayed >= 0.9", 0, 1) == (0, 1)


EUROPE_PMC_SEARCH = {
    "https://www.ebi.ac.uk/europepmc/webservices/rest/search": (
        200,
        {
            "resultList": {
                "result": [
                    {
                        "title": "A paper",
                        "authorList": {"author": [{"lastName": "Lovelace", "firstName": "Ada"}]},
                        "journalInfo": {"journal": {"title": "Journal of Tests"}},
                        "pubYear": "2024",
                        "pmid": "123456",
                        "pmcid": "PMC7654321",
                        "doi": "10.1000/known",
                    }
                ]
            }
        },
    ),
}


@pytest.mark.parametrize("given", ["PMC7654321", "123456"])
def test_a_pmcid_or_pmid_resolves_through_europe_pmc(monkeypatch, given):
    # Europe PMC gives the DOI back, which once clashed with the DOI the lookup started from.
    stub(monkeypatch, EUROPE_PMC_SEARCH)
    found = lookup.publication(given)
    assert found["title"] == "A paper"
    assert found["doi"] == "10.1000/known"
    assert found["pmid"] == "123456"
    assert found["pmcid"] == "PMC7654321"


def test_the_open_text_is_tried_again_after_a_fault(monkeypatch):
    tries = []

    def flaky(url, **_):
        tries.append(url)
        if len(tries) == 1:
            raise httpx.ReadTimeout("slow")
        return http.Fetched(200, ARTICLE.encode())

    monkeypatch.setattr(fulltext, "get", flaky)
    assert "Random forest." in fulltext.epmc_text("PMC7654321")
    assert len(tries) == 2


EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/"


@pytest.mark.parametrize("fault", [httpx.ReadTimeout("slow"), (503, b"unavailable")])
def test_the_open_text_comes_from_pmc_when_europe_pmc_is_down(monkeypatch, fault):
    stub(monkeypatch, {EUROPE_PMC: fault, EFETCH: (200, ARTICLE.encode())})
    found = fulltext.open_paper("PMC7654321")
    assert found.source == "PubMed Central"
    assert "Random forest." in found.text


def test_pmc_without_a_body_is_not_the_text_and_europe_pmc_is_asked_again(monkeypatch):
    front = b"<article><front><title>A paper</title></front></article>"
    asked = stub(monkeypatch, {EUROPE_PMC: (503, b""), EFETCH: (200, front)})
    assert fulltext.open_paper("PMC7654321") == fulltext.OpenPaper(None, None)
    assert len(asked.asked) == 3


def test_a_paper_europe_pmc_has_no_text_for_is_not_asked_of_pmc(monkeypatch):
    asked = stub(monkeypatch, {EFETCH: (200, ARTICLE.encode())})
    assert fulltext.open_paper("PMC7654321").text is None
    assert len(asked.asked) == 1


def test_a_pmcid_resolves_through_the_doi_of_pmc_when_europe_pmc_is_down(monkeypatch):
    ids = {"records": [{"pmid": 123456, "pmcid": "PMC7654321", "doi": "10.1000/known"}]}
    converter = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv"
    stub(monkeypatch, {**EPMC, converter: (200, ids), EUROPE_PMC: httpx.ReadTimeout("slow")})
    found = lookup.publication("PMC7654321")
    assert (found["title"], found["doi"], found["pmid"], found["source"]) == (
        "A paper",
        "10.1000/known",
        "123456",
        "CrossRef",
    )
