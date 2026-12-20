from datetime import datetime
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient

from studyroom import auth, clock, store
from studyroom.api import app

pytestmark = pytest.mark.security


@pytest.fixture
def security_client():
    with TestClient(app) as client:
        yield client


def bearer(student_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer uid:{student_id}"}


@pytest.mark.xfail(
    strict=True,
    reason="INC-SEC-01: development UID authentication remains the default provider",
)
def test_default_identity_provider_does_not_accept_forgeable_uid_tokens(security_client):
    auth.reset_identity_provider()

    response = security_client.get("/bookings", headers=bearer("1001"))

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_non_owner_cannot_list_cancel_or_check_in_another_students_booking(
    security_client,
):
    start = datetime(2026, 11, 4, 10)
    response = security_client.post(
        "/bookings",
        headers=bearer("1001"),
        json={"room": "Α-1", "start": start.isoformat()},
    )
    assert response.status_code == HTTPStatus.CREATED
    booking_id = response.json()["id"]
    before = (store.get_booking(booking_id).status, store.get_booking(booking_id).checked_in_at)

    listed = security_client.get("/bookings", headers=bearer("1002"))
    cancelled = security_client.delete(
        f"/bookings/{booking_id}",
        headers=bearer("1002"),
    )
    clock.set_clock(lambda: datetime(2026, 11, 4, 9, 50))
    checked_in = security_client.post(
        f"/bookings/{booking_id}/checkin",
        headers=bearer("1002"),
    )

    assert listed.status_code == HTTPStatus.OK
    assert listed.json() == []
    assert cancelled.status_code == HTTPStatus.NOT_FOUND
    assert checked_in.status_code == HTTPStatus.CONFLICT
    item = store.get_booking(booking_id)
    assert (item.status, item.checked_in_at) == before
