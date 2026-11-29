from datetime import datetime, timedelta
from http import HTTPStatus

import pytest

from studyroom import auth as auth_module, booking, store, waitlist
from studyroom.models import Booking

pytestmark = pytest.mark.api

DEFAULT_CREDENTIAL = "uid:1001"


def auth(credential=DEFAULT_CREDENTIAL):
    return {"Authorization": f"Bearer {credential}"}


def booking_body(**overrides):
    return {
        "room": "Α-1",
        "start": "2026-11-04T10:00:00",
        **overrides,
    }


@pytest.mark.smoke
def test_TC_IT_01_API1_creates_booking_with_defaults(api_client):
    response = api_client.post("/bookings", json=booking_body(), headers=auth())

    assert response.status_code == HTTPStatus.CREATED
    data = response.json()
    assert data == {
        "id": data["id"],
        "room": "Α-1",
        "start": "2026-11-04T10:00:00",
        "hours": 1,
        "status": "active",
    }
    assert len(store.bookings_for_student("1001")) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"room": "Α-1"},
        {"room": "Α-1", "start": "not-a-date"},
        booking_body(members="1002"),
        booking_body(start="2026-11-04T10:00:00+02:00"),
        booking_body(hours="not-an-integer"),
        booking_body(hours=True),
        booking_body(unexpected="field"),
    ],
    ids=[
        "missing-field",
        "invalid-date",
        "members-not-list",
        "timezone-aware",
        "bad-hours-type",
        "boolean-hours",
        "extra-field",
    ],
)
def test_TC_IT_02_API1_invalid_body_is_422_without_mutation(api_client, body):
    before = [(item.id, item.status) for item in store.all_bookings()]

    response = api_client.post("/bookings", json=body, headers=auth())

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert [(item.id, item.status) for item in store.all_bookings()] == before


def _prepare_blocked_student(_body, now):
    store.get_student("1001").blocked_until = now + timedelta(days=14)


def _prepare_inactive_room(_body, _now):
    store.get_room("Α-1").active = False


def _prepare_room_conflict(_body, now):
    booking.create_booking(
        "1002", "Α-1", datetime(2026, 11, 4, 10), now=now
    )


def _prepare_daily_limit(body, now):
    booking.create_booking(
        "1001", "Α-2", datetime(2026, 11, 3, 11), hours=2, now=now
    )
    body["start"] = "2026-11-03T13:00:00"


_BOOKING_REJECTION_SETUP = {
    "unknown-room": {"room": "NO-SUCH-ROOM"},
    "past-time": {"start": "2026-11-03T09:00:00"},
    "closed-sunday": {"start": "2026-11-08T10:00:00"},
    "outside-window": {"start": "2026-11-16T10:00:00"},
    "group-minimum": {"room": "Γ-1"},
    "invalid-hours": {"hours": 0},
}
_BOOKING_REJECTION_STATE = {
    "inactive-room": _prepare_inactive_room,
    "blocked-student": _prepare_blocked_student,
    "room-conflict": _prepare_room_conflict,
    "daily-limit": _prepare_daily_limit,
}


@pytest.mark.parametrize(
    "case",
    [
        "unknown-room",
        "inactive-room",
        "past-time",
        "closed-sunday",
        "outside-window",
        "blocked-student",
        "room-conflict",
        "daily-limit",
        "group-minimum",
        "invalid-hours",
    ],
)
def test_TC_IT_03_API1_booking_rule_rejection_is_409_without_mutation(
    api_client, api_now, case
):
    body = booking_body()
    body.update(_BOOKING_REJECTION_SETUP.get(case, {}))
    state_setup = _BOOKING_REJECTION_STATE.get(case)
    if state_setup is not None:
        state_setup(body, api_now["value"])

    before = [(item.id, item.status) for item in store.all_bookings()]
    response = api_client.post("/bookings", json=body, headers=auth())

    assert response.status_code == HTTPStatus.CONFLICT
    assert "detail" in response.json()
    assert [(item.id, item.status) for item in store.all_bookings()] == before


def test_TC_IT_04_API1_same_request_twice_returns_conflict_without_duplicate(api_client):
    body = booking_body()
    first = api_client.post("/bookings", json=body, headers=auth())
    before = [(item.id, item.status) for item in store.bookings_for_student("1001")]

    second = api_client.post("/bookings", json=body, headers=auth())

    assert first.status_code == HTTPStatus.CREATED
    assert second.status_code == HTTPStatus.CONFLICT
    assert [(item.id, item.status) for item in store.bookings_for_student("1001")] == before


def test_TC_IT_05_API2_lists_only_current_users_upcoming_bookings(api_client):
    booking.create_booking(
        "1001", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
    )
    booking.create_booking(
        "1002", "Α-2", datetime(2026, 11, 4, 11), now=datetime(2026, 11, 3, 10)
    )

    response = api_client.get("/bookings", headers=auth())

    assert response.status_code == HTTPStatus.OK
    assert len(response.json()) == 1
    assert response.json()[0]["room"] == "Α-1"
    assert set(response.json()[0]) == {"id", "room", "start", "hours", "status"}
    repeated = api_client.get("/bookings", headers=auth())
    assert repeated.json() == response.json()


def test_TC_IT_06_API3_cancels_booking_and_repeated_delete_is_conflict(api_client):
    created = api_client.post("/bookings", json=booking_body(), headers=auth()).json()

    response = api_client.delete(f"/bookings/{created['id']}", headers=auth())
    after_first = [(item.id, item.status) for item in store.all_bookings()]
    repeated = api_client.delete(f"/bookings/{created['id']}", headers=auth())

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"id": created["id"], "status": "cancelled"}
    assert repeated.status_code == HTTPStatus.CONFLICT
    assert [(item.id, item.status) for item in store.all_bookings()] == after_first


@pytest.mark.parametrize(
    ("token", "booking_id"),
    [("uid:1001", "missing"), ("uid:1002", "owned-by-1001")],
    ids=["missing", "other-owner"],
)
def test_TC_IT_07_API3_not_found_or_other_owner_is_404_without_mutation(
    api_client, token, booking_id
):
    existing = None
    if booking_id == "owned-by-1001":
        existing = booking.create_booking(
            "1001", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
        )
    before = [(item.id, item.status) for item in store.all_bookings()]
    target = existing.id if existing else booking_id

    response = api_client.delete(f"/bookings/{target}", headers=auth(token))

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert [(item.id, item.status) for item in store.all_bookings()] == before


def test_TC_IT_08_API4_checks_in_booking(api_client, api_now):
    created = api_client.post("/bookings", json=booking_body(), headers=auth()).json()
    api_now["value"] = datetime(2026, 11, 4, 9, 50)

    response = api_client.post(f"/bookings/{created['id']}/checkin", headers=auth())

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"id": created["id"], "status": "checked_in"}
    assert store.get_booking(created["id"]).checked_in_at == api_now["value"]
    before = (
        store.get_booking(created["id"]).status,
        store.get_booking(created["id"]).checked_in_at,
    )
    repeated = api_client.post(f"/bookings/{created['id']}/checkin", headers=auth())
    assert repeated.status_code == HTTPStatus.CONFLICT
    assert (
        store.get_booking(created["id"]).status,
        store.get_booking(created["id"]).checked_in_at,
    ) == before


@pytest.mark.parametrize("case", ["missing", "not-owner"])
def test_TC_IT_09_API4_missing_or_ineligible_booking_has_no_mutation(api_client, case):
    if case == "not-owner":
        item = booking.create_booking(
            "1001", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
        )
        booking_id = item.id
    else:
        booking_id = "missing"
    before = [(item.id, item.status, item.checked_in_at) for item in store.all_bookings()]
    token = "uid:1002" if case == "not-owner" else "uid:1001"

    response = api_client.post(f"/bookings/{booking_id}/checkin", headers=auth(token))

    expected_status = (
        HTTPStatus.CONFLICT if case == "not-owner" else HTTPStatus.NOT_FOUND
    )
    assert response.status_code == expected_status
    assert [(item.id, item.status, item.checked_in_at) for item in store.all_bookings()] == before


def test_TC_IT_10_API5_joins_waitlist_and_duplicate_request_has_no_mutation(api_client):
    booking.create_booking(
        "1002", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
    )
    body = booking_body()

    first = api_client.post("/waitlist", json=body, headers=auth())
    entry_date = datetime(2026, 11, 4).date()
    before = [(item.id, item.status) for item in waitlist.entries("Α-1", entry_date)]
    repeated = api_client.post("/waitlist", json=body, headers=auth())

    assert first.status_code == HTTPStatus.CREATED
    assert first.json()["status"] == "waiting"
    assert repeated.status_code == HTTPStatus.CONFLICT
    assert [
        (item.id, item.status) for item in waitlist.entries("Α-1", entry_date)
    ] == before


@pytest.mark.parametrize("case", ["free-room", "cutoff", "limit"])
def test_TC_IT_11_API5_waitlist_rule_rejections_are_409_without_mutation(
    api_client, api_now, case
):
    start = datetime(2026, 11, 4, 10)
    if case == "cutoff":
        api_now["value"] = datetime(2026, 11, 4, 9, 30)
        booking.create_booking("1002", "Α-1", start, now=datetime(2026, 11, 3, 10))
    elif case == "limit":
        target_start = datetime(2026, 11, 4, 10)
        occupied_slots = [
            ("Α-2", datetime(2026, 11, 4, 11)),
            ("Β-1", datetime(2026, 11, 4, 12)),
            ("Β-2", datetime(2026, 11, 4, 13)),
        ]
        for room, start in occupied_slots:
            booking.create_booking(
                "1002",
                room,
                start,
                now=datetime(2026, 11, 3, 10),
            )
            waitlist.join(
                "1001", room, start, now=datetime(2026, 11, 3, 10)
            )
        booking.create_booking(
            "1002", "Α-1", target_start, now=datetime(2026, 11, 3, 10)
        )

    before_bookings = [(item.id, item.status) for item in store.all_bookings()]
    before_entries = list(waitlist.entries("Α-1", start.date()))
    response = api_client.post("/waitlist", json=booking_body(), headers=auth())

    assert response.status_code == HTTPStatus.CONFLICT
    assert [(item.id, item.status) for item in store.all_bookings()] == before_bookings
    assert waitlist.entries("Α-1", start.date()) == before_entries


def test_TC_IT_12_API5_leave_waitlist_and_repeat_is_conflict(api_client):
    booking.create_booking(
        "1002", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
    )
    joined = api_client.post("/waitlist", json=booking_body(), headers=auth()).json()

    response = api_client.delete(f"/waitlist/{joined['id']}", headers=auth())
    repeated = api_client.delete(f"/waitlist/{joined['id']}", headers=auth())

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"id": joined["id"], "status": "left"}
    assert repeated.status_code == HTTPStatus.CONFLICT
    assert waitlist.get_entry(joined["id"]).status == "left"


def test_TC_IT_13_API5_waitlist_delete_not_found_or_other_owner_is_404(api_client):
    booking.create_booking(
        "1002", "Α-1", datetime(2026, 11, 4, 10), now=datetime(2026, 11, 3, 10)
    )
    joined = api_client.post("/waitlist", json=booking_body(), headers=auth()).json()
    before = waitlist.get_entry(joined["id"]).status

    other_owner = api_client.delete(f"/waitlist/{joined['id']}", headers=auth("uid:1002"))
    missing = api_client.delete("/waitlist/unknown", headers=auth())

    assert (
        other_owner.status_code
        == missing.status_code
        == HTTPStatus.NOT_FOUND
    )
    assert waitlist.get_entry(joined["id"]).status == before


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/bookings", booking_body()),
        ("get", "/bookings", None),
        ("delete", "/bookings/unknown", None),
        ("post", "/bookings/unknown/checkin", None),
        ("post", "/waitlist", booking_body()),
        ("delete", "/waitlist/unknown", None),
    ],
)
@pytest.mark.parametrize("token", [None, "uid:9999"], ids=["missing-token", "unknown-user"])
def test_TC_IT_14_all_endpoints_require_valid_bearer_without_mutation(
    api_client, method, path, body, token
):
    before_bookings = [(item.id, item.status) for item in store.all_bookings()]
    before_entries = list(waitlist.entries("Α-1", datetime(2026, 11, 4).date()))
    headers = {} if token is None else auth(token)

    response = api_client.request(method.upper(), path, json=body, headers=headers)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert [(item.id, item.status) for item in store.all_bookings()] == before_bookings
    assert waitlist.entries("Α-1", datetime(2026, 11, 4).date()) == before_entries


def test_TC_IT_15_identity_service_unavailable_returns_503_without_mutation(api_client):
    class UnavailableIdentityProvider:
        def current_user(self, token):
            raise auth_module.IdentityServiceUnavailable("service unavailable")

    auth_module.set_identity_provider(UnavailableIdentityProvider())
    before = store.all_bookings()

    response = api_client.post("/bookings", json=booking_body(), headers=auth())

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert store.all_bookings() == before


@pytest.mark.xfail(
    strict=True,
    reason="INC-02: core booking validation accepts unknown group members",
)
def test_TC_IT_24_API1_invalid_group_member_is_409_without_mutation(api_client):
    body = booking_body(members=["9999"])
    before = [(item.id, item.status) for item in store.all_bookings()]

    response = api_client.post("/bookings", json=body, headers=auth())

    assert response.status_code == HTTPStatus.CONFLICT
    assert [(item.id, item.status) for item in store.all_bookings()] == before


def test_TC_IT_25_API5_invalid_body_is_422_without_mutation(api_client):
    before = list(waitlist.entries("Α-1", datetime(2026, 11, 4).date()))

    response = api_client.post(
        "/waitlist",
        json={"room": "Α-1", "start": "not-a-date"},
        headers=auth(),
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert waitlist.entries("Α-1", datetime(2026, 11, 4).date()) == before


@pytest.mark.parametrize(
    ("current_time", "expected_status"),
    [
        (datetime(2026, 11, 8, 19, 59, 59), HTTPStatus.CONFLICT),
        (datetime(2026, 11, 8, 20, 0), HTTPStatus.CREATED),
    ],
    ids=["before-weekly-opening", "at-weekly-opening"],
)
def test_TC_IT_27_API1_respects_sunday_opening_boundary(
    api_client, api_now, current_time, expected_status
):
    api_now["value"] = current_time
    before = list(store.all_bookings())

    response = api_client.post(
        "/bookings",
        json=booking_body(start="2026-11-16T10:00:00"),
        headers=auth(),
    )

    assert response.status_code == expected_status
    if expected_status == HTTPStatus.CONFLICT:
        assert store.all_bookings() == before
    else:
        assert len(store.bookings_for_student("1001")) == 1


@pytest.mark.parametrize(
    ("current_time", "expected_status"),
    [
        (datetime(2026, 11, 8, 19, 59, 59), HTTPStatus.CONFLICT),
        (datetime(2026, 11, 8, 20, 0), HTTPStatus.CREATED),
    ],
    ids=["before-weekly-opening", "at-weekly-opening"],
)
def test_TC_IT_28_API5_respects_sunday_opening_boundary(
    api_client, api_now, current_time, expected_status
):
    api_now["value"] = current_time
    booking_start = datetime(2026, 11, 16, 10)
    store.add_booking(
        Booking(
            "1002",
            "Α-1",
            booking_start,
            1,
            [],
            datetime(2026, 11, 8, 19),
        )
    )

    response = api_client.post(
        "/waitlist",
        json=booking_body(start=booking_start.isoformat()),
        headers=auth(),
    )

    assert response.status_code == expected_status
    if expected_status == HTTPStatus.CONFLICT:
        assert waitlist.entries("Α-1", booking_start.date()) == []
    else:
        assert len(waitlist.entries("Α-1", booking_start.date())) == 1
