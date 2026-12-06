from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from time import sleep

import pytest

from studyroom import booking, notify, rules, store, sweep_no_shows, waitlist
from studyroom.booking import BookingError
from studyroom.models import ACTIVE, CANCELLED, LATE_CANCEL, NO_SHOW, Booking
from studyroom.penalties import count_missed

pytestmark = pytest.mark.integration


def test_INC_01_overlapping_concurrent_bookings_only_confirm_one(monkeypatch):
    """Two simultaneous API-like requests must not reserve the same room interval."""
    now = datetime(2026, 11, 15, 20)
    start = datetime(2026, 11, 23, 10)
    ready = Barrier(2)
    add_booking = store.add_booking

    def delayed_add(item):
        sleep(0.05)
        add_booking(item)

    monkeypatch.setattr(store, "add_booking", delayed_add)

    def submit(student_id, members):
        ready.wait(timeout=2)
        try:
            return booking.create_booking(
                student_id,
                "Β-1",
                start,
                hours=2,
                members=members,
                now=now,
            )
        except BookingError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda args: submit(*args),
                [
                    ("1001", ["1002", "1003"]),
                    ("1003", ["1001", "1002"]),
                ],
            )
        )

    accepted = [result for result in results if isinstance(result, Booking)]
    rejected = [result for result in results if isinstance(result, BookingError)]
    assert len(accepted) == 1
    assert len(rejected) == 1
    assert len(store.bookings_for_room("Β-1", start.date())) == 1
    assert len(notify.SENT) == 1


def test_INC_01_waitlist_promotion_and_direct_booking_are_atomic(monkeypatch):
    """A direct request racing a promotion cannot create two bookings."""
    now = datetime(2026, 11, 15, 20)
    start = datetime(2026, 11, 23, 10)
    blocker = booking.create_booking("1002", "Β-1", start, hours=2, now=now)
    entry = waitlist.join("1003", "Β-1", start, hours=2, now=now)
    blocker.status = CANCELLED
    ready = Barrier(2)
    add_booking = store.add_booking
    confirmations_before = len(notify.SENT)

    def delayed_add(item):
        sleep(0.05)
        add_booking(item)

    monkeypatch.setattr(store, "add_booking", delayed_add)

    def direct_request():
        ready.wait(timeout=2)
        try:
            return booking.create_booking(
                "1001", "Β-1", start, hours=2, now=now
            )
        except BookingError as exc:
            return exc

    def promotion():
        ready.wait(timeout=2)
        try:
            waitlist.promote("Β-1", start.date(), now)
            return None
        except BookingError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as executor:
        direct, promoted = list(executor.map(lambda fn: fn(), [direct_request, promotion]))

    live_bookings = [
        item
        for item in store.bookings_for_room("Β-1", start.date())
        if item.status == ACTIVE
    ]
    assert len(live_bookings) == 1
    assert entry.status in {"waiting", "booked"}
    assert (entry.status == "booked") == isinstance(direct, BookingError)
    assert not isinstance(promoted, BookingError)
    assert len(notify.SENT) - confirmations_before == 1


def test_INC_02_imported_miss_outside_window_does_not_trigger_block():
    """An imported no-show older than 30 days is not a third recent missed booking."""
    now = datetime(2026, 11, 19, 12, 16)
    imported_no_show = Booking(
        "1002",
        "Α-1",
        datetime(2026, 10, 19, 18),
        1,
        [],
        datetime(2026, 10, 16, 13, 25),
        status=NO_SHOW,
    )
    imported_cancellation = Booking(
        "1002",
        "Α-2",
        datetime(2026, 10, 26, 10),
        1,
        [],
        datetime(2026, 10, 21, 8, 51),
        status=CANCELLED,
    )
    recent_late_cancel = Booking(
        "1002",
        "Β-1",
        datetime(2026, 11, 10, 14),
        1,
        [],
        datetime(2026, 11, 9, 10, 15),
        status=LATE_CANCEL,
    )
    current_booking = Booking(
        "1002",
        "Α-1",
        datetime(2026, 11, 19, 12),
        1,
        [],
        datetime(2026, 11, 18, 9),
    )
    future_booking = Booking(
        "1002",
        "Β-1",
        datetime(2026, 11, 24, 10),
        1,
        [],
        datetime(2026, 11, 18, 9, 5),
    )
    for item in (
        imported_no_show,
        imported_cancellation,
        recent_late_cancel,
        current_booking,
        future_booking,
    ):
        store.add_booking(item)

    missed = sweep_no_shows(now=now)

    assert current_booking in missed
    assert count_missed("1002", now) == rules.MISSED_LIMIT - 1
    assert store.get_student("1002").blocked_until is None
    assert future_booking.status == ACTIVE
