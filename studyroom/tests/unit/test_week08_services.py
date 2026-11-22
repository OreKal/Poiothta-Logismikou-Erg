"""Contract tests for the injectable services used by StudyRoom."""

from datetime import datetime
from email.message import EmailMessage

import pytest

from studyroom import auth, booking, clock, notify, store
from studyroom.models import Booking
from studyroom.notify import SmtpEmailSender


@pytest.mark.parametrize(
    ("token", "student_id"),
    [
        ("uid:1001", "1001"),
        ("uid:9001", "9001"),
        ("uid:9999", None),
        ("", None),
        ("not-a-uid-token", None),
    ],
    ids=["student", "staff", "unknown", "empty", "malformed"],
)
def test_TC_UT_05_fake_identity_provider_matches_default_contract(token, student_id):
    """TC-UT-05 · Verify fake identity handling against the legacy provider."""
    fake_result = auth.current_user(token)
    real_result = auth.UidIdentityProvider().current_user(token)

    assert fake_result == real_result
    assert (fake_result.id if fake_result else None) == student_id


def test_TC_UT_06_fake_clock_is_deterministic_and_advances(fake_clock):
    """TC-UT-06 · Verify the fake clock contract and provider wiring."""
    expected = datetime(2026, 11, 3, 10)

    assert fake_clock.now() == expected
    assert clock.now() == expected
    assert fake_clock.advance(minutes=12) == datetime(2026, 11, 3, 10, 12)
    assert clock.now() == datetime(2026, 11, 3, 10, 12)


def test_TC_UT_14_validate_booking_uses_injected_clock_by_default(fake_clock):
    start = datetime(2026, 11, 4, 10)

    assert booking.validate_booking("1001", "Α-1", start, 1, []) is None


def test_TC_UT_13_default_clock_provider_returns_naive_local_datetime():
    """TC-UT-13 · Verify the production clock preserves the model's local time."""
    clock.reset_clock()

    current = clock.now()

    assert isinstance(current, datetime)
    assert current.tzinfo is None


def test_TC_UT_07_fake_email_sender_captures_messages_from_notification(fake_email_sender):
    """TC-UT-07 · Verify the fake satisfies the sender contract."""
    student = store.get_student("1001")
    booking = Booking(
        student_id=student.id,
        room_code="Α-1",
        start=datetime(2026, 11, 4, 10),
        hours=1,
        members=[],
        created_at=datetime(2026, 11, 3, 10),
    )

    notify.send_confirmation(student, booking)

    assert len(fake_email_sender.messages) == 1
    assert isinstance(fake_email_sender.messages[0], EmailMessage)
    assert fake_email_sender.messages[0] is notify.SENT[-1]


def test_TC_UT_12_reminders_use_installed_clock_when_now_is_omitted(
    fake_clock, fake_email_sender
):
    """TC-UT-12 · The cron entry point uses the injected clock by default."""
    booking = Booking(
        student_id="1001",
        room_code="Α-1",
        start=fake_clock.now().replace(minute=55),
        hours=1,
        members=[],
        created_at=fake_clock.now(),
    )
    store.add_booking(booking)

    assert notify.send_reminders() == 1
    assert len(fake_email_sender.messages) == 1


def test_TC_UT_08_smtp_sender_uses_only_injected_transport():
    """TC-UT-08 · Verify SMTP adapter composition without a network connection."""

    class SmtpStub:
        def __init__(self):
            self.messages = []

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def send_message(self, message):
            self.messages.append(message)

    smtp = SmtpStub()
    hosts = []

    def smtp_factory(host):
        hosts.append(host)
        return smtp

    message = EmailMessage()
    message["To"] = "student@example.edu"
    sender = SmtpEmailSender(host="smtp.example.edu", smtp_factory=smtp_factory)

    sender.send(message)

    assert hosts == ["smtp.example.edu"]
    assert smtp.messages == [message]


def test_TC_UT_11_smtp_sender_does_not_open_transport_without_host():
    """TC-UT-11 · Preserve the no-SMTP-host behavior without network access."""
    sender = SmtpEmailSender(
        host="",
        smtp_factory=lambda _host: pytest.fail("SMTP transport must not be created"),
    )

    sender.send(EmailMessage())
