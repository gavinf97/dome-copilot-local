"""The open PDF of a paper that was found, through the server, with the demo stand-ins."""

import shutil
import subprocess

import pytest

from dome_copilot.server.app import STATIC
from dome_copilot.server.fakes import small_pdf

from .conftest import make_client
from .test_runs import FORM, events


def found(client, identifier="10.1234/marbles.2025.7"):
    return client.post("/api/resolve", json={"identifier": identifier}).json()


def test_the_lookup_says_the_licence_and_offers_the_pdf(client):
    paper = found(client)
    assert paper["licence"] == "CC BY 4.0"
    assert paper["licenceUrl"] == "https://creativecommons.org/licenses/by/4.0/"
    assert (paper["openAccess"], paper["openPdf"]) == (True, True)


def test_the_pdf_comes_with_the_token(client):
    response = client.post("/api/paper-pdf", json={"id": found(client)["id"]})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    assert 'filename="PMC9000001.pdf"' in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF-")
    assert response.content == small_pdf()


def test_the_pdf_is_not_given_without_the_token(client):
    lookup = found(client)["id"]
    with make_client() as bare:
        bare.headers.pop("x-dome-token")
        response = bare.post("/api/paper-pdf", json={"id": lookup})
        assert response.status_code == 401
        bare.headers["x-dome-token"] = "a-wrong-token"
        assert bare.post("/api/paper-pdf", json={"id": lookup}).status_code == 401
    assert b"%PDF" not in response.content


def test_a_paper_without_an_open_licence_has_no_pdf(client):
    paper = found(client, "10.1234/closed.403")
    assert (paper["licence"], paper["openAccess"], paper["openPdf"]) == (None, False, False)
    response = client.post("/api/paper-pdf", json={"id": paper["id"]})
    assert response.status_code == 409
    assert "add it yourself" in response.json()["detail"]


@pytest.mark.parametrize(("body", "status"), [({"id": "gone"}, 410), ({}, 400)])
def test_a_lost_or_missing_lookup_is_said_plainly(client, body, status):
    assert client.post("/api/paper-pdf", json=body).status_code == status


def test_a_reply_that_is_not_a_pdf_is_not_passed_on(services, store):
    async def not_a_pdf(found):
        return b"<html>Just a moment</html>"

    services.paper_pdf = not_a_pdf
    with make_client(services, store) as client:
        response = client.post("/api/paper-pdf", json={"id": found(client)["id"]})
    assert response.status_code == 502
    assert response.json()["detail"] == "The PDF could not be downloaded, so add it yourself."


def test_a_pdf_over_the_file_limit_is_not_passed_on(services, store):
    with make_client(services, store, max_file=100) as client:
        response = client.post("/api/paper-pdf", json={"id": found(client)["id"]})
    assert response.status_code == 502


def test_the_downloaded_pdf_runs_as_the_paper_with_the_known_details(client, services):
    paper = found(client)
    data = client.post("/api/paper-pdf", json={"id": paper["id"]}).content
    files = [("pdf", ("PMC9000001.pdf", data, "application/pdf"))]
    response = client.post("/api/runs", data=FORM | {"resolved": paper["id"]}, files=files)
    assert response.status_code == 200, response.text
    assert any(e["type"] == "done" for e in events(response))
    job = services.runs[0]
    assert job.pdfs == [data]
    assert job.text is None
    assert job.publication["pmcid"] == "PMC9000001"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_script_parses():
    done = subprocess.run(
        [shutil.which("node") or "node", "--check", str(STATIC / "app.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
