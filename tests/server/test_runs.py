"""Uploads, limits and the run stream in the shape of contracts/copilot-events.md."""

import asyncio
import json

import httpx
import pytest

from dome_copilot.server.app import MAX_FILE, MAX_TOTAL, create_app
from dome_copilot.server.services import NULL_TEXT, PATHS

from .conftest import BASE, ORIGIN, PORT, TOKEN, make_client, pdf

MB = 1024 * 1024

# Each event type and the fields it must carry, from contracts/copilot-events.md.
SHAPE = {
    "started": {"model", "promptVersion", "pages", "characters"},
    "warning": {"code", "message", "document", "page"},
    "stage": {"stage", "message"},
    "gate": {"isMachineLearning", "reason"},
    "answer": {"path", "value", "quote", "page", "document", "quoteVerified"},
    "review": {"kind", "paths", "reason", "changed"},
    "publication": {"field", "value", "page"},
    "detail": {"path", "key", "value", "quote", "page", "document", "quoteVerified"},
    "progress": {"done", "total"},
    "usage": {"inputTokens", "outputTokens", "costUsd"},
    "error": {"code", "message", "fatal"},
    "done": {"answers"},
}
FORM = {"provider": "ollama", "model": "qwen3:8b"}


def events(response) -> list[dict]:
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def check_shape(stream: list[dict]) -> None:
    for event in stream:
        assert event["type"] in SHAPE, event
        missing = SHAPE[event["type"]] - set(event)
        assert not missing, (event["type"], missing)


def test_the_limits_are_20_mb_a_file_and_200_mb_in_all(client):
    assert MAX_FILE == 20 * MB
    assert MAX_TOTAL == 200 * MB
    assert client.get("/api/info").json()["limits"] == {"fileMb": 20, "totalMb": 200, "files": 50}


def test_a_run_streams_events_in_the_v3_shape(client, services):
    files = [("pdf", ("paper.pdf", pdf(), "application/pdf"))]
    response = client.post("/api/runs", data=FORM, files=files)
    assert response.status_code == 200, response.text
    run_id = response.headers["x-run-id"]
    stream = events(response)
    check_shape(stream)
    kinds = [e["type"] for e in stream]
    assert kinds[0] == "stage"
    assert kinds[-1] == "done"
    started = next(e for e in stream if e["type"] == "started")
    assert started["runId"] == run_id
    assert started["model"] == "qwen3:8b"
    answers = [e for e in stream if e["type"] == "answer"]
    assert [a["path"] for a in answers] == list(PATHS)
    for a in answers:
        if a["value"] == NULL_TEXT:
            assert a["quote"] is None
            assert a["quoteVerified"] is False
    assert any(not a["quoteVerified"] and a["quote"] for a in answers)
    assert stream[-1]["answers"] == 21
    assert services.runs[0].choice.base_url == "http://127.0.0.1:11434"
    assert len(services.runs[0].pdfs) == 1


def test_supplements_follow_the_paper(client, services):
    files = [
        ("pdf", ("paper.pdf", pdf(), "application/pdf")),
        ("pdf", ("supplement.pdf", pdf(3000), "application/pdf")),
    ]
    response = client.post("/api/runs", data=FORM, files=files)
    stream = events(response)
    check_shape(stream)
    assert [len(p) for p in services.runs[0].pdfs] == [2000, 3000]
    assert any(e["type"] == "warning" and e["document"] == 1 for e in stream)


def test_a_run_from_an_identifier_uses_its_open_text(client, services):
    found = client.post("/api/resolve", json={"identifier": "10.1234/marbles.2025.7"}).json()
    assert found["fullText"] is True
    assert found["publication"]["title"]
    response = client.post("/api/runs", data=FORM | {"resolved": found["id"]})
    assert response.status_code == 200, response.text
    check_shape(events(response))
    job = services.runs[0]
    assert job.pdfs == []
    assert job.text
    assert job.publication["doi"] == "10.1234/marbles.2025.7"


def test_a_run_needs_a_paper(client):
    response = client.post("/api/runs", data=FORM, files=[("other", ("x.txt", b"x", "text/plain"))])
    assert response.status_code == 400
    assert "PDF" in response.json()["detail"]


def test_a_lost_lookup_is_said_plainly(client):
    response = client.post("/api/runs", data=FORM | {"resolved": "gone"})
    assert response.status_code == 410


def test_a_file_that_is_not_a_pdf_is_refused(client):
    files = [("pdf", ("paper.pdf", b"<html>not a pdf</html>", "application/pdf"))]
    response = client.post("/api/runs", data=FORM, files=files)
    assert response.status_code == 415
    assert response.json()["detail"] == "The paper is not a PDF."


def test_a_file_over_20_mb_is_refused(client, services):
    files = [
        ("pdf", ("paper.pdf", pdf(), "application/pdf")),
        ("pdf", ("big.pdf", pdf(MAX_FILE + 1), "application/pdf")),
    ]
    response = client.post("/api/runs", data=FORM, files=files)
    assert response.status_code == 413
    assert response.json()["detail"] == "Supplement 1 is larger than 20 MB."
    assert services.runs == []


def test_files_over_the_total_are_refused(services, store):
    with make_client(services, store, max_file=2 * MB, max_total=3 * MB) as small:
        files = [
            ("pdf", ("a.pdf", pdf(int(1.6 * MB)), "application/pdf")),
            ("pdf", ("b.pdf", pdf(int(1.6 * MB)), "application/pdf")),
        ]
        response = small.post("/api/runs", data=FORM, files=files)
    assert response.status_code == 413
    assert response.json()["detail"] == "The files are larger than 3 MB together."
    assert services.runs == []


def test_a_body_over_the_total_is_refused_before_it_is_read(services, store):
    with make_client(services, store, max_file=1 * MB, max_total=1 * MB) as small:
        files = [("pdf", ("a.pdf", pdf(int(2.5 * MB)), "application/pdf"))]
        response = small.post("/api/runs", data=FORM, files=files)
    assert response.status_code == 413
    assert services.runs == []


def test_a_key_is_needed_for_a_provider_that_requires_one(client):
    files = [("pdf", ("paper.pdf", pdf(), "application/pdf"))]
    response = client.post("/api/runs", data={"provider": "openai", "model": "x"}, files=files)
    assert response.status_code == 400
    assert response.json()["detail"] == "Add your OpenAI key."


def test_a_failing_run_ends_with_a_fatal_error_event(client, services):
    async def broken(request, emit):
        await emit({"type": "stage", "stage": "reading", "message": "Reading the paper."})
        raise RuntimeError("sk-secret in a message")

    services.start_run = broken
    files = [("pdf", ("paper.pdf", pdf(), "application/pdf"))]
    stream = events(client.post("/api/runs", data=FORM, files=files))
    check_shape(stream)
    assert stream[-1]["type"] == "error"
    assert stream[-1]["fatal"] is True
    assert "sk-secret" not in json.dumps(stream)


def test_cancel_with_nothing_running(client):
    response = client.post("/api/runs/cancel", json={})
    assert response.json() == {"cancelled": False}


@pytest.mark.parametrize(
    ("field", "value", "mode"),
    [
        ("mode", "large", "large"),
        ("mode", "small", "small"),
        ("mode", "short-context", "short-context"),
        # The pipeline numbers of older pages still work.
        ("pipeline", "2", "large"),
        ("pipeline", "1", "small"),
        ("pipeline", "3", "short-context"),
    ],
)
def test_every_mode_is_accepted(client, services, field, value, mode):
    files = [("pdf", ("paper.pdf", pdf(), "application/pdf"))]
    response = client.post("/api/runs", data=FORM | {field: value}, files=files)
    stream = events(response)
    check_shape(stream)
    assert any(e["type"] == "review" for e in stream) is (mode != "small")
    assert any(e.get("stage") == "indexing" for e in stream) is (mode == "short-context")
    for bad in ({"pipeline": "4"}, {"mode": "medium"}):
        assert client.post("/api/runs", data=FORM | bad, files=files).status_code == 400


def test_two_starts_at_once_give_one_run_and_one_409(services, store):
    app = create_app(services, token=TOKEN, port=PORT, settings=store)
    built = httpx.Request(
        "POST", f"{BASE}/api/runs", data=FORM, files=[("pdf", ("p.pdf", pdf(), "application/pdf"))]
    )
    body = built.read()
    headers = {
        "content-type": built.headers["content-type"],
        "content-length": str(len(body)),
        "x-dome-token": TOKEN,
        "origin": ORIGIN,
    }

    async def slowly():
        # The body arrives late, so both starts are waiting for their form at the same time.
        await asyncio.sleep(0.05)
        yield body

    async def both():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
            return await asyncio.gather(
                *(client.post("/api/runs", content=slowly(), headers=headers) for _ in range(2))
            )

    statuses = sorted(r.status_code for r in asyncio.run(both()))
    assert statuses == [200, 409]


def test_a_refused_start_lets_the_next_one_run(client):
    assert client.post("/api/runs", data=FORM).status_code == 400
    files = [("pdf", ("paper.pdf", pdf(), "application/pdf"))]
    assert client.post("/api/runs", data=FORM, files=files).status_code == 200
