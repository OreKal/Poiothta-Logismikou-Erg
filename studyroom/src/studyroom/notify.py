"""Ειδοποιήσεις με email (Σ12, Δ3)."""

from __future__ import annotations

import os
import smtplib
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Protocol

from . import clock, store

SMTP_HOST = os.environ.get("STUDYROOM_SMTP", "")
SENDER = "studyroom@library.example.edu"

SENT: list[EmailMessage] = []   # αντίγραφα όσων στάλθηκαν, για έλεγχο


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SmtpEmailSender:
    def __init__(
        self,
        host: str = SMTP_HOST,
        smtp_factory: Callable = smtplib.SMTP,
    ) -> None:
        self.host = host
        self.smtp_factory = smtp_factory

    def send(self, message: EmailMessage) -> None:
        if self.host:
            with self.smtp_factory(self.host) as smtp:
                smtp.send_message(message)


_default_sender = SmtpEmailSender()
_email_sender: EmailSender = _default_sender


def set_email_sender(sender: EmailSender) -> None:
    global _email_sender
    _email_sender = sender


def reset_email_sender() -> None:
    set_email_sender(_default_sender)


def _send(to, subject, body):
    msg = EmailMessage()
    msg["From"] = SENDER
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    SENT.append(msg)
    _email_sender.send(msg)


def send_confirmation(student, booking, *, from_waitlist: bool = False):
    if student.lang == "en":
        subject = "StudyRoom: booking confirmed"
        body = f"Room {booking.room_code}, {booking.start:%d/%m %H:%M}, {booking.hours} h."
        if from_waitlist:
            body += " This booking was made from the waitlist."
    else:
        subject = "StudyRoom: επιβεβαίωση κράτησης"
        body = f"Αίθουσα {booking.room_code}, {booking.start:%d/%m %H:%M}, {booking.hours} ώρες."
        if from_waitlist:
            body += " Η κράτηση έγινε από τη λίστα αναμονής."
    _send(student.email, subject, body)


def send_waitlist_expired(student, reason: str) -> None:
    if student.lang == "en":
        subject = "StudyRoom: waitlist entry expired"
        body = f"Your waitlist entry expired: {reason}"
    else:
        subject = "StudyRoom: έληξε η εγγραφή αναμονής"
        body = f"Η εγγραφή σας στη λίστα αναμονής έληξε: {reason}"
    _send(student.email, subject, body)


def send_block_notice(student, cancelled):
    if student.lang == "en":
        subject = "StudyRoom: account blocked"
        body = f"Blocked until {student.blocked_until:%d/%m %H:%M}. Cancelled: {len(cancelled)}."
    else:
        subject = "StudyRoom: αποκλεισμός λογαριασμού"
        body = f"Αποκλεισμός έως {student.blocked_until:%d/%m %H:%M}. Ακυρώθηκαν: {len(cancelled)}."
    _send(student.email, subject, body)


def send_reminders(now: datetime | None = None):
    """Υπενθύμιση μία ώρα πριν την έναρξη. Καλείται από cron κάθε 10 λεπτά."""
    if now is None:
        now = clock.now()
    count = 0
    for b in store.all_bookings():
        if b.status == "active" and now + timedelta(minutes=50) <= b.start < now + timedelta(minutes=60):
            student = store.get_student(b.student_id)
            if student.lang == "en":
                _send(student.email, "StudyRoom: reminder", f"Room {b.room_code} at {b.start:%H:%M}.")
            else:
                _send(student.email, "StudyRoom: υπενθύμιση", f"Αίθουσα {b.room_code} στις {b.start:%H:%M}.")
            count += 1
    return count
