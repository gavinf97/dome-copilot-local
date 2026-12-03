import pytest
from fastapi.testclient import TestClient

from dome_copilot.server.app import create_app
from dome_copilot.server.fakes import FakeServices
from dome_copilot.server.settings import MemoryKeys, SettingsStore

PORT = 8123
TOKEN = "start-up-token-for-tests"
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = BASE


def make_client(services=None, settings=None, **limits) -> TestClient:
    app = create_app(
        services or FakeServices(),
        token=TOKEN,
        port=PORT,
        settings=settings,
        **limits,
    )
    return TestClient(app, base_url=BASE, headers={"x-dome-token": TOKEN, "origin": ORIGIN})


@pytest.fixture
def store(tmp_path):
    return SettingsStore(tmp_path / "settings.json", MemoryKeys())


@pytest.fixture
def services():
    return FakeServices()


@pytest.fixture
def client(services, store):
    with make_client(services, store) as c:
        yield c


def pdf(size: int = 2_000) -> bytes:
    head = b"%PDF-1.7\n"
    return head + b"0" * max(0, size - len(head))
