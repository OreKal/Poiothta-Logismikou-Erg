from datetime import datetime, timedelta

import pytest

from studyroom import store, waitlist
from studyroom.booking import BookingError, cancel_booking, create_booking, sweep_no_shows
from studyroom.models import AUTO_CANCELLED, Booking, NO_SHOW
from studyroom.penalties import apply_penalties


def test_join_rejects_when_room_is_free(now):
    with pytest.raises(BookingError, match="ελεύθερη"):
        waitlist.join(
            "1001",
            "Α-1",
            datetime(2026, 11, 4, 10, 0),
            now=now,
        )


def test_join_creates_waiting_entry_when_another_student_holds_room(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)

    entry = waitlist.join("1002", "Α-1", start, now=now)

    assert entry.student_id == "1002"
    assert entry.room_code == "Α-1"
    assert entry.start == start
    assert entry.hours == 1
    assert entry.members == []
    assert entry.created_at == now
    assert entry.booking_id is None
    assert entry.status == "waiting"
    assert store.bookings_for_student("1002") == []


def test_join_uses_injected_clock_when_now_is_omitted(fake_clock):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start)

    entry = waitlist.join("1002", "Α-1", start)

    assert entry.created_at == fake_clock.now()


@pytest.mark.parametrize("restriction", ["blocked", "overlapping-booking"])
def test_join_still_enforces_non_room_booking_rules(now, restriction):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    if restriction == "blocked":
        store.get_student("1002").blocked_until = now + timedelta(hours=1)
    else:
        create_booking("1002", "Α-2", start, now=now)

    with pytest.raises(BookingError):
        waitlist.join("1002", "Α-1", start, now=now)


def test_join_rejects_duplicate_room_and_start_for_same_student(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    waitlist.join("1002", "Α-1", start, now=now)

    with pytest.raises(BookingError, match="εγγραφή αναμονής"):
        waitlist.join("1002", "Α-1", start, now=now)


def test_join_rejects_fourth_waiting_entry_for_student(now):
    slots = [
        ("Α-1", datetime(2026, 11, 4, 10, 0)),
        ("Α-2", datetime(2026, 11, 5, 10, 0)),
        ("Β-1", datetime(2026, 11, 6, 10, 0)),
        ("Β-2", datetime(2026, 11, 7, 10, 0)),
    ]
    for room_code, start in slots[:3]:
        create_booking("1001", room_code, start, now=now)
        waitlist.join("1002", room_code, start, now=now)

    room_code, start = slots[3]
    create_booking("1001", room_code, start, now=now)
    with pytest.raises(BookingError, match="3"):
        waitlist.join("1002", room_code, start, now=now)


def test_waitlist_entries_do_not_count_toward_daily_booking_limit(now):
    requests = [
        ("1001", "Α-1", datetime(2026, 11, 4, 10, 0)),
        ("1003", "Α-2", datetime(2026, 11, 4, 12, 0)),
        ("1004", "Β-1", datetime(2026, 11, 4, 14, 0)),
    ]
    for blocker_id, room_code, start in requests:
        create_booking(blocker_id, room_code, start, now=now)
        waitlist.join("1002", room_code, start, now=now)

    waiting = [
        entry
        for _, room_code, start in requests
        for entry in waitlist.entries(room_code, start.date())
    ]
    assert len(waiting) == 3


def test_waitlist_entry_does_not_trigger_no_show_penalty(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)

    assert not apply_penalties("1002", now=now)
    assert store.get_student("1002").blocked_until is None
    assert entry.status == "waiting"


def test_leaving_waitlist_frees_one_of_three_slots(now):
    slots = [
        ("Α-1", datetime(2026, 11, 4, 10, 0)),
        ("Α-2", datetime(2026, 11, 5, 10, 0)),
        ("Β-1", datetime(2026, 11, 6, 10, 0)),
        ("Β-2", datetime(2026, 11, 7, 10, 0)),
    ]
    entries = []
    for room_code, start in slots[:3]:
        create_booking("1001", room_code, start, now=now)
        entries.append(waitlist.join("1002", room_code, start, now=now))
    room_code, start = slots[3]
    create_booking("1001", room_code, start, now=now)

    with pytest.raises(BookingError, match="3"):
        waitlist.join("1002", room_code, start, now=now)
    waitlist.leave(entries[0].id, "1002", now=now)

    replacement = waitlist.join("1002", room_code, start, now=now)
    assert replacement.status == "waiting"


def test_join_rejects_when_start_is_within_thirty_minutes(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    join_now = datetime(2026, 11, 4, 9, 30)

    with pytest.raises(BookingError, match="30 λεπτά"):
        waitlist.join("1002", "Α-1", start, now=join_now)


def test_entries_preserve_join_order_across_different_start_times(now):
    day = datetime(2026, 11, 4).date()
    earlier = datetime(2026, 11, 4, 10, 0)
    later = datetime(2026, 11, 4, 12, 0)
    create_booking("1001", "Α-1", earlier, now=now)
    create_booking("1003", "Α-1", later, now=now)

    later_entry = waitlist.join("1002", "Α-1", later, now=now)
    earlier_entry = waitlist.join("1004", "Α-1", earlier, now=now)

    assert waitlist.entries("Α-1", day) == [later_entry, earlier_entry]
    assert waitlist.entries("Α-2", day) == []
    assert waitlist.entries("Α-1", day + timedelta(days=1)) == []


def test_entries_include_left_and_expired_states(now):
    day = datetime(2026, 11, 4).date()
    left_start = datetime(2026, 11, 4, 10, 0)
    expired_start = datetime(2026, 11, 4, 12, 0)
    create_booking("1001", "Α-1", left_start, now=now)
    create_booking("1003", "Α-1", expired_start, now=now)
    left = waitlist.join("1002", "Α-1", left_start, now=now)
    expired = waitlist.join("1004", "Α-1", expired_start, now=now)

    waitlist.leave(left.id, "1002", now=now)
    waitlist.expire(now=expired_start - timedelta(minutes=30))

    assert waitlist.entries("Α-1", day) == [left, expired]
    assert [entry.status for entry in waitlist.entries("Α-1", day)] == [
        "left",
        "expired",
    ]


def test_reset_clears_all_waitlist_entries(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    waitlist.join("1002", "Α-1", start, now=now)

    waitlist.reset()

    assert waitlist.entries("Α-1", start.date()) == []


def test_student_can_leave_waiting_entry(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)

    left = waitlist.leave(entry.id, "1002", now=now)

    assert left is entry
    assert entry.status == "left"


def test_cancel_booking_uses_injected_clock_when_now_is_omitted(fake_clock):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start)

    cancelled = cancel_booking(held.id, "1001")

    assert cancelled.status == "cancelled"
    assert cancelled.cancelled_at == fake_clock.now()


@pytest.mark.parametrize(
    "actor,leave_first",
    [("1001", False), ("1002", True)],
    ids=["not-owner", "already-left"],
)
def test_leave_rejects_non_owner_or_non_waiting_entry(now, actor, leave_first):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    if leave_first:
        waitlist.leave(entry.id, "1002", now=now)

    with pytest.raises(BookingError):
        waitlist.leave(entry.id, actor, now=now)


def test_expire_marks_entry_when_thirty_minutes_remain(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)

    expired = waitlist.expire(now=start - timedelta(minutes=30))

    assert expired == [entry]
    assert entry.status == "expired"


def test_time_expiration_is_silent_and_idempotent(now, fake_email_sender):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    fake_email_sender.messages.clear()
    expiration_time = start - timedelta(minutes=30)

    assert waitlist.expire(now=expiration_time) == [entry]
    assert waitlist.expire(now=expiration_time) == []
    assert entry.status == "expired"
    assert fake_email_sender.messages == []


def test_expire_uses_injected_clock_when_now_is_omitted(fake_clock):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start)
    entry = waitlist.join("1002", "Α-1", start)
    fake_clock.current = start - timedelta(minutes=30)

    assert waitlist.expire() == [entry]


def test_sweep_no_shows_expires_waitlist_entries(now):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)

    missed = sweep_no_shows(now=start - timedelta(minutes=30))

    assert missed == []
    assert entry.status == "expired"


def test_sweep_no_shows_uses_injected_clock_when_now_is_omitted(fake_clock):
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start)
    entry = waitlist.join("1002", "Α-1", start)
    fake_clock.current = start - timedelta(minutes=30)

    assert sweep_no_shows() == []
    assert entry.status == "expired"


def test_cancellation_promotes_waiting_entry_to_booking(now, fake_email_sender):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    fake_email_sender.messages.clear()

    cancel_booking(held.id, "1001", now=now)

    assert entry.status == "booked"
    assert entry.booking_id is not None
    promoted = store.get_booking(entry.booking_id)
    assert promoted.student_id == "1002"
    assert len(fake_email_sender.messages) == 1
    assert "λίστα αναμονής" in fake_email_sender.messages[0].get_content()


def test_waitlist_promotion_confirmation_uses_student_language(now, fake_email_sender):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    waitlist.join("1003", "Α-1", start, now=now)
    fake_email_sender.messages.clear()

    cancel_booking(held.id, "1001", now=now)

    assert len(fake_email_sender.messages) == 1
    message = fake_email_sender.messages[0]
    assert message["To"] == "1003@uni.example.edu"
    assert message["Subject"] == "StudyRoom: booking confirmed"
    assert "This booking was made from the waitlist." in message.get_content()


def test_promotion_waits_until_the_entire_requested_interval_is_free(now):
    start = datetime(2026, 11, 4, 10, 0)
    first_half = create_booking("1001", "Α-1", start, hours=1, now=now)
    second_half = create_booking(
        "1003",
        "Α-1",
        start + timedelta(hours=1),
        hours=1,
        now=now,
    )
    entry = waitlist.join("1002", "Α-1", start, hours=2, now=now)

    cancel_booking(first_half.id, "1001", now=now)

    assert entry.status == "waiting"
    cancel_booking(second_half.id, "1003", now=now)

    assert entry.status == "booked"
    assert store.get_booking(entry.booking_id).hours == 2


def test_promotion_preserves_waitlisted_hours_and_group(now):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Β-1", start, now=now)
    entry = waitlist.join(
        "1002",
        "Β-1",
        start,
        hours=2,
        members=["1003", "1004"],
        now=now,
    )

    cancel_booking(held.id, "1001", now=now)

    promoted = store.get_booking(entry.booking_id)
    assert promoted.student_id == "1002"
    assert promoted.hours == 2
    assert promoted.members == ["1003", "1004"]


def test_promotion_skips_busy_interval_and_books_later_free_interval(now):
    earlier = datetime(2026, 11, 4, 10, 0)
    later = datetime(2026, 11, 4, 12, 0)
    create_booking("1001", "Α-1", earlier, now=now)
    later_booking = create_booking("1003", "Α-1", later, now=now)
    earlier_entry = waitlist.join("1002", "Α-1", earlier, now=now)
    later_entry = waitlist.join("1004", "Α-1", later, now=now)

    cancel_booking(later_booking.id, "1003", now=now)

    assert earlier_entry.status == "waiting"
    assert later_entry.status == "booked"


def test_promotion_books_only_first_waiter_for_same_interval(now):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    first = waitlist.join("1002", "Α-1", start, now=now)
    second = waitlist.join("1003", "Α-1", start, now=now)

    cancel_booking(held.id, "1001", now=now)

    assert first.status == "booked"
    assert second.status == "waiting"


def test_cancellation_inside_cutoff_expires_waiter_without_email(now, fake_email_sender):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    fake_email_sender.messages.clear()

    cancel_booking(
        held.id,
        "1001",
        now=start - timedelta(minutes=30),
    )

    assert entry.status == "expired"
    assert fake_email_sender.messages == []


def test_promotion_ignores_entries_that_are_no_longer_waiting(now):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    waitlist.leave(entry.id, "1002", now=now)

    cancel_booking(held.id, "1001", now=now)

    assert entry.status == "left"
    assert store.bookings_for_student("1002") == []


@pytest.mark.parametrize(
    ("student_id", "expected_heading"),
    [
        ("1002", "Η εγγραφή σας στη λίστα αναμονής έληξε:"),
        ("1003", "Your waitlist entry expired:"),
    ],
    ids=["Greek", "English"],
)
def test_promotion_expires_and_explains_when_student_is_blocked(
    student_id, expected_heading, now, fake_email_sender
):
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join(student_id, "Α-1", start, now=now)
    student = store.get_student(student_id)
    student.blocked_until = now + timedelta(days=1)
    fake_email_sender.messages.clear()

    cancel_booking(held.id, "1001", now=now)

    assert entry.status == "expired"
    assert len(fake_email_sender.messages) == 1
    message = fake_email_sender.messages[0]
    assert message["To"] == student.email
    assert expected_heading in message.get_content()
    assert "αποκλεισμό" in message.get_content()


def test_blocking_student_cancels_their_waitlist_entries(now):
    for days_ago in (1, 2, 3):
        missed_at = now - timedelta(days=days_ago)
        store.add_booking(
            Booking("1002", "Α-2", missed_at, 1, [], missed_at, status=NO_SHOW)
        )
    start = datetime(2026, 11, 4, 10, 0)
    create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)

    assert apply_penalties("1002", now=now)
    assert entry.status == "cancelled"


def test_penalty_auto_cancellation_promotes_next_waitlist_entry(now, fake_email_sender):
    for days_ago in (1, 2, 3):
        missed_at = now - timedelta(days=days_ago)
        store.add_booking(
            Booking("1001", "Α-2", missed_at, 1, [], missed_at, status=NO_SHOW)
        )
    start = datetime(2026, 11, 4, 10, 0)
    held = create_booking("1001", "Α-1", start, now=now)
    entry = waitlist.join("1002", "Α-1", start, now=now)
    fake_email_sender.messages.clear()

    assert apply_penalties("1001", now=now)

    assert held.status == AUTO_CANCELLED
    assert entry.status == "booked"
    promoted = store.get_booking(entry.booking_id)
    assert promoted.student_id == "1002"
    assert any(
        message["To"] == "1002@uni.example.edu"
        and "λίστα αναμονής" in message.get_content()
        for message in fake_email_sender.messages
    )
