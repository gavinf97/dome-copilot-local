"""A paper's licence and its open PDF, with every public service played by a stub. No network."""

import asyncio
import hashlib

import httpx
import pytest

from dome_copilot.server.services import Resolved, ServiceError
from dome_copilot.server.wiring import RealServices
from dome_copilot.sources import http, openaccess

from .server.conftest import make_client
from .test_sources import EPMC, stub

PDF = b"%PDF-1.7\n" + b"0" * 2_000
SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com/"
LISTING = (
    b"<ListBucketResult><CommonPrefixes><Prefix>PMC7654321.1/</Prefix></CommonPrefixes>"
    b"<CommonPrefixes><Prefix>PMC7654321.2/</Prefix></CommonPrefixes></ListBucketResult>"
)
RENDER = "https://europepmc.org/articles/PMC7654321?pdf=render"


def found_in_europe_pmc(**item):
    record = {"pmcid": "PMC7654321", "pmid": "123456", "doi": "10.1000/known", **item}
    return {SEARCH: (200, {"resultList": {"result": [record]}})}


def in_bucket(pdf=PDF, *, md5=None, licence="CC BY", open_access=True, pdf_url=None):
    md5 = md5 or hashlib.md5(pdf, usedforsecurity=False).hexdigest()
    record = {
        "pmcid": "PMC7654321",
        "is_pmc_openaccess": open_access,
        "license_code": licence,
        "pdf_url": pdf_url or f"s3://pmc-oa-opendata/PMC7654321.2/PMC7654321.2.pdf?md5={md5}",
    }
    return {
        f"{BUCKET}PMC7654321.2/PMC7654321.2.json": (200, record),
        f"{BUCKET}PMC7654321.2/PMC7654321.2.pdf": (200, pdf),
        BUCKET: (200, LISTING),
    }


# The licence


def test_a_cc_by_paper_shows_its_licence_with_the_version_and_deed():
    url = "https://creativecommons.org/licenses/by/4.0/"
    assert openaccess.licence("cc by", url) == ("CC BY 4.0", url)
    assert openaccess.licence("cc by-nc-nd", "http://creativecommons.org/licenses/by-nc-nd/3.0/")[
        1
    ] == ("https://creativecommons.org/licenses/by-nc-nd/3.0/")
    assert openaccess.licence("cc0") == (
        "CC0",
        "https://creativecommons.org/publicdomain/zero/1.0/",
    )


def test_a_licence_without_a_version_has_no_deed_and_another_licence_keeps_its_name():
    assert openaccess.licence("cc by") == ("CC BY", None)
    # The version of another licence is not taken.
    assert openaccess.licence("cc by", "https://creativecommons.org/licenses/by-nc/4.0/") == (
        "CC BY",
        None,
    )
    assert openaccess.licence("other-oa") == ("other-oa", None)
    assert openaccess.licence(None) == (None, None)
    assert openaccess.licence(None, "https://creativecommons.org/licenses/by-sa/4.0/") == (
        "CC BY-SA 4.0",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    )


def test_europe_pmc_says_whether_a_paper_is_open(monkeypatch):
    stub(monkeypatch, found_in_europe_pmc(license="cc by", isOpenAccess="Y", hasPDF="Y"))
    found = openaccess.access(pmcid="PMC7654321")
    assert found == openaccess.Access(True, "cc by", True, "PMC7654321")
    assert found.open_pdf is True


@pytest.mark.parametrize(
    "item",
    [
        {"isOpenAccess": "N", "hasPDF": "Y"},
        {"license": "cc by", "isOpenAccess": "N", "hasPDF": "Y"},
        {"license": "other-oa", "isOpenAccess": "Y", "hasPDF": "Y"},
        {"license": "cc by", "isOpenAccess": "Y", "hasPDF": "N"},
    ],
)
def test_no_open_pdf_is_offered_without_an_open_licence(monkeypatch, item):
    stub(monkeypatch, found_in_europe_pmc(**item))
    assert openaccess.access(pmid="123456").open_pdf is False


def test_a_paper_europe_pmc_does_not_know_is_not_open_and_a_fault_is_not_checked(monkeypatch):
    stub(monkeypatch, {SEARCH: (200, {"resultList": {"result": []}})})
    assert openaccess.access(doi="10.1000/known") == openaccess.Access()
    stub(monkeypatch, {SEARCH: httpx.ConnectError("down")})
    assert openaccess.access(doi="10.1000/known") is None


def test_pmc_says_whether_a_paper_is_open_when_europe_pmc_is_down(monkeypatch):
    stub(monkeypatch, {SEARCH: (503, b""), **in_bucket()})
    assert openaccess.access(pmcid="PMC7654321") == openaccess.Access(
        True, "cc by", True, "PMC7654321"
    )
    stub(monkeypatch, {SEARCH: (503, b""), **in_bucket(open_access=False)})
    assert openaccess.access(pmcid="PMC7654321").open_pdf is False
    stub(monkeypatch, {SEARCH: (503, b"")})
    assert openaccess.access(pmcid="PMC7654321") is None


def test_the_page_gets_the_licence_of_a_cc_by_paper(monkeypatch):
    xml = (
        '<article><front><license xlink:href="https://creativecommons.org/licenses/by/4.0/">'
        "<license-p>Open access.</license-p></license></front><body><p>Random forest.</p></body>"
        "</article>"
    )
    answers = {
        **EPMC,
        "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7654321/fullTextXML": (
            200,
            xml.encode(),
        ),
        **found_in_europe_pmc(license="cc by", isOpenAccess="Y", hasPDF="Y"),
    }
    stub(monkeypatch, answers)
    with make_client(RealServices()) as client:
        found = client.post("/api/resolve", json={"identifier": "10.1000/known"}).json()
    assert found["fullText"] is True
    assert found["licence"] == "CC BY 4.0"
    assert found["licenceUrl"] == "https://creativecommons.org/licenses/by/4.0/"
    assert (found["openAccess"], found["openPdf"]) == (True, True)


def test_the_page_says_when_there_is_no_licence(monkeypatch):
    stub(monkeypatch, {**EPMC, **found_in_europe_pmc(isOpenAccess="N", hasPDF="N")})
    found = asyncio.run(RealServices().resolve("10.1000/known"))
    assert (found.licence, found.licence_url, found.open_access, found.open_pdf) == (
        None,
        None,
        False,
        False,
    )
    # The open text still comes, as before.
    assert "Random forest." in found.text


# The PDF


def test_the_open_pdf_comes_from_the_latest_version_in_pmc_and_is_checked(monkeypatch):
    asked = stub(monkeypatch, in_bucket())
    assert openaccess.pdf("PMC7654321") == PDF
    assert asked.asked[-1] == f"{BUCKET}PMC7654321.2/PMC7654321.2.pdf"
    # Every address of the PDF was asked with the hosts allowed.
    assert asked.hosts == [openaccess.PDF_HOSTS] * 3


def test_a_reply_that_is_not_a_pdf_is_refused(monkeypatch):
    page = b"<!DOCTYPE html><title>Just a moment...</title>"
    asked = stub(monkeypatch, {**in_bucket(page), RENDER: (200, page)})
    with pytest.raises(openaccess.NoPdf) as refused:
        openaccess.pdf("PMC7654321")
    assert refused.value.reason == openaccess.FAILED
    assert "add it yourself" in refused.value.reason
    # Europe PMC was tried after PMC.
    assert asked.asked[-1] == RENDER


def test_europe_pmc_is_tried_when_pmc_has_no_copy(monkeypatch):
    stub(monkeypatch, {BUCKET: (200, b"<ListBucketResult/>"), RENDER: (200, PDF)})
    assert openaccess.pdf("PMC7654321") == PDF


def test_a_pdf_that_does_not_match_its_md5_sum_is_refused(monkeypatch):
    stub(monkeypatch, in_bucket(md5="0" * 32))
    with pytest.raises(openaccess.NoPdf):
        openaccess.pdf("PMC7654321")


def test_a_paper_pmc_lists_as_not_open_is_never_downloaded(monkeypatch):
    for answers in (in_bucket(open_access=False), in_bucket(licence="TDM")):
        asked = stub(monkeypatch, {**answers, RENDER: (200, PDF)})
        with pytest.raises(openaccess.NoPdf) as refused:
            openaccess.pdf("PMC7654321")
        assert refused.value.reason == openaccess.NOT_OPEN
        assert not any(url.endswith(".pdf") or url == RENDER for url in asked.asked)


def test_a_pdf_somewhere_else_is_not_asked_for(monkeypatch):
    elsewhere = "s3://another-bucket/PMC7654321.2/PMC7654321.2.pdf"
    asked = stub(monkeypatch, in_bucket(pdf_url=elsewhere))
    with pytest.raises(openaccess.NoPdf):
        openaccess.pdf("PMC7654321")
    assert "another-bucket" not in " ".join(asked.asked)


def test_a_pdf_that_is_too_large_is_refused(monkeypatch):
    answers = in_bucket()
    answers[f"{BUCKET}PMC7654321.2/PMC7654321.2.pdf"] = http.TooLarge()
    stub(monkeypatch, answers)
    with pytest.raises(openaccess.NoPdf) as refused:
        openaccess.pdf("PMC7654321")
    assert refused.value.reason == openaccess.TOO_LARGE
    assert openaccess.MAX_PDF == 20 * 1024 * 1024


def test_the_pdf_is_asked_for_with_the_limit_of_the_page(monkeypatch):
    limits = []

    def get(url, **options):
        limits.append(options["limit"])
        raise http.TooLarge

    monkeypatch.setattr(openaccess, "get", get)
    with pytest.raises(openaccess.NoPdf):
        openaccess._download(RENDER)
    assert limits == [20 * 1024 * 1024]


def test_an_identifier_that_is_not_a_pmcid_is_not_asked(monkeypatch):
    asked = stub(monkeypatch, {})
    with pytest.raises(openaccess.NoPdf):
        openaccess.pdf("PMC1/../../x")
    assert asked.asked == []


def test_the_server_never_asks_for_the_pdf_of_a_paper_without_an_open_licence(monkeypatch):
    asked = stub(monkeypatch, in_bucket())
    closed = Resolved({"pmcid": "PMC7654321"}, open_access=False, open_pdf=False)
    with pytest.raises(ServiceError) as refused:
        asyncio.run(RealServices().paper_pdf(closed))
    assert refused.value.status == 409
    assert asked.asked == []
    opened = Resolved({"pmcid": "PMC7654321"}, open_access=True, open_pdf=True)
    assert asyncio.run(RealServices().paper_pdf(opened)) == PDF


def test_a_failed_download_is_said_plainly_and_never_as_401(monkeypatch):
    stub(monkeypatch, {})
    opened = Resolved({"pmcid": "PMC7654321"}, open_access=True, open_pdf=True)
    with pytest.raises(ServiceError) as failed:
        asyncio.run(RealServices().paper_pdf(opened))
    assert failed.value.status == 502
    assert failed.value.message == "The PDF could not be downloaded, so add it yourself."
