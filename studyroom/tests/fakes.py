"""Reusable unit-test doubles for the injectable StudyRoom services."""

from __future__ import annotations

from datetime import datetime, timedelta
from email.message import EmailMessage

from studyroom import store
from studyroom.models import Student


class FakeClock:
    def __init__(self, current: datetime):
        self.current = current

    def now(self) -> datetime:
        return self.current

    def advance(self, **delta: int) -> datetime:
        self.current += timedelta(**delta)
        return self.current


class FakeEmailSender:
    def __init__(self):
        self.messages: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.messages.append(message)


class FakeIdentityProvider:
    def current_user(self, token: str) -> Student | None:
        if not token or not token.startswith("uid:"):
            return None
        return store.get_student(token[4:])
