from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from studyroom.api import app, get_now


@pytest.fixture
def api_now():
    return {"value": datetime(2026, 11, 3, 10, 0)}


@pytest.fixture
def api_client(api_now):
    app.dependency_overrides[get_now] = lambda: api_now["value"]
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
