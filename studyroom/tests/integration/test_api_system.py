from datetime import timedelta
from email.message import EmailMessage
from http import HTTPStatus

import httpx
import pytest

from studyroom import auth, notify, store, waitlist
from studyroom.api import app, get_now
from studyroom.models import ACTIVE, NO_SHOW, Booking
from studyroom.penalties import apply_penalties

pytestmark = pytest.mark.integration


def headers(student_id="1001"):
    return {"Authorization": f"Bearer uid:{student_id}"}


def body(room="Α-1", start="2026-11-04T10:00:00"):
    return {"room": room, "start": start}


@pytest.mark.smoke
def test_TC_IT_16_end_to_end_booking_waitlist_cancel_and_promotion(api_client):
    original = api_client.post(
        "/bookings", json=body(), headers=headers("1002")
    )
    waiting = api_client.post("/waitlist", json=body(), headers=headers())

    cancelled = api_client.delete(
        f"/bookings/{original.json()['id']}", headers=headers("1002")
    )
    promoted = waitlist.get_entry(waiting.json()["id"])
    listed = api_client.get("/bookings", headers=headers())

    assert original.status_code == HTTPStatus.CREATED
    assert waiting.status_code == HTTPStatus.CREATED
    assert cancelled.status_code == HTTPStatus.OK
    assert promoted.status == "booked"
    assert promoted.booking_id == listed.json()[0]["id"]
    assert listed.json()[0]["status"] == ACTIVE
    assert store.get_booking(original.json()["id"]).status == "cancelled"


@pytest.mark.parametrize(
    ("failure", "expected_status"),
    [
        ("unauthorized", HTTPStatus.UNAUTHORIZED),
        ("maintenance", HTTPStatus.SERVICE_UNAVAILABLE),
        ("timeout", HTTPStatus.SERVICE_UNAVAILABLE),
    ],
)
def test_TC_IT_17_identity_failures_never_fall_back_or_mutate(
    api_client, failure, expected_status
):
    def respond(request):
        if failure == "unauthorized":
            return httpx.Response(401)
        if failure == "maintenance":
            return httpx.Response(503)
        raise httpx.ReadTimeout("identity request timed out", request=request)

    provider = auth.HttpIdentityProvider(
        "https://identity.example.test",
        transport=httpx.MockTransport(respond),
    )
    auth.set_identity_provider(provider)
    before_bookings = [(item.id, item.status) for item in store.all_bookings()]

    response = api_client.post("/bookings", json=body(), headers=headers())

    assert response.status_code == expected_status
    assert [(item.id, item.status) for item in store.all_bookings()] == before_bookings
    provider.close()


@pytest.mark.xfail(
    strict=True,
    reason="INC-08: required booking confirmation is lost on email failure",
)
def test_TC_IT_18_failed_confirmation_does_not_fail_booking_creation(api_now):
    class FailingEmailSender:
        def send(self, message: EmailMessage) -> None:
            raise OSError("SMTP unavailable")

    notify.set_email_sender(FailingEmailSender())
    from fastapi.testclient import TestClient

    app.dependency_overrides[get_now] = lambda: api_now["value"]
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post("/bookings", json=body(), headers=headers())
    finally:
        app.dependency_overrides.clear()

    assert len(store.bookings_for_student("1001")) == 1
    assert response.status_code == HTTPStatus.CREATED


@pytest.mark.xfail(
    strict=True,
    reason="INC-09: mandatory block notice is lost on email failure",
)
def test_TC_IT_19_failed_block_notice_does_not_abort_penalty_processing(now):
    class FailingEmailSender:
        def send(self, message: EmailMessage) -> None:
            raise OSError("SMTP unavailable")

    notify.set_email_sender(FailingEmailSender())
    for days_ago in (1, 2, 3):
        missed = Booking(
            "1001",
            "Α-1",
            now - timedelta(days=days_ago),
            1,
            [],
            now - timedelta(days=days_ago),
            status=NO_SHOW,
        )
        store.add_booking(missed)
    future = Booking("1001", "Α-2", now + timedelta(days=1), 1, [], now)
    store.add_booking(future)
    notification_failed = False

    try:
        apply_penalties("1001", now)
    except OSError:
        notification_failed = True

    assert store.get_student("1001").blocked_until == now + timedelta(days=14)
    assert future.status == "auto_cancelled"
    assert notification_failed is False
