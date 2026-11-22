"""Characterization of the StudyRoom 0.1 notification and admin interfaces."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studyroom import admin, notify, store
from studyroom.models import ACTIVE, CHECKED_IN, Booking

EXPECTED_REMINDER_COUNT = 2
REFERENCE_NOW = datetime(2026, 11, 3, 10)
ADMIN_ACTION_CASES = [
    {
        "action": "book",
        "user_id": "1003",
        "expected_message": "Booking confirmed",
        "booking_action": "create_booking",
        "expected_args": ("1003", "Α-1", datetime(2026, 11, 24, 10), 1, []),
        "expected_kwargs": {"now": REFERENCE_NOW},
    },
    {
        "action": "cancel",
        "user_id": "1003",
        "expected_message": "Cancelled",
        "booking_action": "cancel_booking",
        "expected_args": ("BK-test", "1003"),
        "expected_kwargs": {"now": REFERENCE_NOW},
    },
    {
        "action": "checkin",
        "user_id": "1001",
        "expected_message": "Έγινε check-in",
        "booking_action": "check_in",
        "expected_args": ("BK-test", "1001"),
        "expected_kwargs": {"now": REFERENCE_NOW},
    },
    {
        "action": "staff_checkin",
        "user_id": "9001",
        "expected_message": "Check-in από υπάλληλο",
        "booking_action": "check_in",
        "expected_args": ("BK-test", "9001"),
        "expected_kwargs": {"now": REFERENCE_NOW, "by_staff": True},
    },
]


def _booking(student_id: str, start: datetime, status: str = ACTIVE) -> Booking:
    return Booking(
        student_id=student_id,
        room_code="Α-1",
        start=start,
        hours=1,
        members=[],
        created_at=datetime(2026, 11, 23, 10),
        status=status,
    )


@pytest.mark.parametrize(
    ("student_id", "expected_subject", "expected_body"),
    [
        (
            "1001",
            "StudyRoom: επιβεβαίωση κράτησης",
            "Αίθουσα Α-1, 23/11 12:00, 1 ώρες.",
        ),
        (
            "1003",
            "StudyRoom: booking confirmed",
            "Room Α-1, 23/11 12:00, 1 h.",
        ),
    ],
    ids=["Greek", "English"],
)
def test_TC_UT_01_send_confirmation_records_localized_email(
    student_id, expected_subject, expected_body, fake_email_sender
):
    """TC-UT-01 · Characterize confirmation recipient, language, and SENT."""
    notify.SENT.clear()
    student = store.get_student(student_id)
    booking = _booking(student_id, datetime(2026, 11, 23, 12))

    notify.send_confirmation(student, booking)

    assert len(notify.SENT) == 1
    message = notify.SENT[0]
    assert message["To"] == student.email
    assert message["Subject"] == expected_subject
    assert message.get_content().strip() == expected_body
    assert fake_email_sender.messages == [message]


@pytest.mark.parametrize(
    ("student_id", "expected_subject", "expected_body"),
    [
        (
            "1001",
            "StudyRoom: αποκλεισμός λογαριασμού",
            "Αποκλεισμός έως 30/11 12:00. Ακυρώθηκαν: 2.",
        ),
        (
            "1003",
            "StudyRoom: account blocked",
            "Blocked until 30/11 12:00. Cancelled: 2.",
        ),
    ],
    ids=["Greek", "English"],
)
def test_TC_UT_02_send_block_notice_records_localized_email(
    student_id, expected_subject, expected_body, fake_email_sender
):
    """TC-UT-02 · Characterize block notice recipient, language, and count."""
    notify.SENT.clear()
    student = store.get_student(student_id)
    student.blocked_until = datetime(2026, 11, 30, 12)

    notify.send_block_notice(student, [object(), object()])

    assert len(notify.SENT) == 1
    message = notify.SENT[0]
    assert message["To"] == student.email
    assert message["Subject"] == expected_subject
    assert message.get_content().strip() == expected_body
    assert fake_email_sender.messages == [message]


def test_TC_UT_03_send_reminders_uses_given_clock_and_filters_bookings(
    fake_email_sender,
):
    """TC-UT-03 · Characterize cron window, status filter, and email language."""
    fixed_now = datetime(2026, 11, 23, 11)
    notify.SENT.clear()
    eligible_greek = _booking("1001", fixed_now + timedelta(minutes=50))
    eligible_english = _booking("1003", fixed_now + timedelta(minutes=59))
    too_early = _booking("1001", fixed_now + timedelta(minutes=49))
    too_late = _booking("1001", fixed_now + timedelta(minutes=60))
    checked_in = _booking("1001", fixed_now + timedelta(minutes=55), CHECKED_IN)
    for booking in (eligible_greek, eligible_english, too_early, too_late, checked_in):
        store.add_booking(booking)

    result = notify.send_reminders(now=fixed_now)

    assert result == EXPECTED_REMINDER_COUNT
    assert len(notify.SENT) == EXPECTED_REMINDER_COUNT
    assert fake_email_sender.messages == notify.SENT
    assert [message["To"] for message in notify.SENT] == [
        store.get_student("1001").email,
        store.get_student("1003").email,
    ]
    assert [message["Subject"] for message in notify.SENT] == [
        "StudyRoom: υπενθύμιση",
        "StudyRoom: reminder",
    ]


@pytest.mark.parametrize(
    "case",
    ADMIN_ACTION_CASES,
    ids=["book", "cancel", "checkin", "staff_checkin"],
)
def test_TC_UT_04_admin_handle_dispatches_existing_user_actions(case, monkeypatch):
    """TC-UT-04 · Characterize four action dispatches and legacy user field."""
    action = case["action"]
    create_booking = Mock(return_value=SimpleNamespace(id="BK-test"))
    cancel_booking = Mock(return_value=SimpleNamespace(status="cancelled"))
    check_in = Mock()
    monkeypatch.setattr(admin.booking, "create_booking", create_booking)
    monkeypatch.setattr(admin.booking, "cancel_booking", cancel_booking)
    monkeypatch.setattr(admin.booking, "check_in", check_in)

    request = {"action": action, "user": case["user_id"], "booking": "BK-test"}
    if action == "book":
        request.update({"room": "Α-1", "start": "2026-11-24T10:00:00"})

    result = admin.handle(request)

    assert result["ok"] is True
    assert result["message"] == case["expected_message"]
    getattr(admin.booking, case["booking_action"]).assert_called_once_with(
        *case["expected_args"], **case["expected_kwargs"]
    )
