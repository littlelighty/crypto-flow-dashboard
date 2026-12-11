import json
from pathlib import Path

import pytest
import requests

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def block_real_http(monkeypatch):
    def reject(*args, **kwargs):
        pytest.fail("Tests must mock HTTP")

    monkeypatch.setattr(requests.sessions.Session, "request", reject)


@pytest.fixture
def recorded():
    def read(filename):
        path = FIXTURES / "recorded" / filename
        body = path.read_text(encoding="utf-8")
        return json.loads(body) if path.suffix == ".json" else body

    return read


@pytest.fixture
def synthetic():
    def read(filename):
        path = FIXTURES / "synthetic" / f"TEST_FIXTURE_{filename}.json"
        fixture = json.loads(path.read_text(encoding="utf-8"))
        assert fixture["_comment"] == "TEST DATA — not real market data"
        return fixture

    return read
