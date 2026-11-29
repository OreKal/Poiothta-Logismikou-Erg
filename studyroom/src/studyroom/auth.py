"""Σύνδεση με τον ιδρυματικό λογαριασμό (Σ11, Π10).

Στην έκδοση 0.1 η υπηρεσία ταυτοποίησης του ιδρύματος δεν είναι ακόμη
διαθέσιμη. Το token έχει τη μορφή "uid:<αριθμός μητρώου>" και γίνεται δεκτό
χωρίς έλεγχο. Η πραγματική σύνδεση έρχεται όταν δοθεί πρόσβαση στην υπηρεσία.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from typing import Protocol

import httpx

from . import store
from .models import Student


class IdentityProvider(Protocol):
    def current_user(self, token: str) -> Student | None: ...


class IdentityServiceUnavailable(Exception):
    """The institution identity service could not provide an authentication result."""


class IdentityProviderTimeout(IdentityServiceUnavailable):
    """The identity service did not respond within its configured timeout."""


@dataclass(frozen=True)
class IdentityUserInfo:
    sub: str
    student_id: str
    email: str
    affiliation: str
    exp: datetime


class UidIdentityProvider:
    def current_user(self, token: str) -> Student | None:
        if not token or not token.startswith("uid:"):
            return None
        return store.get_student(token[4:])


class HttpIdentityProvider:
    """Adapter for the institution's documented ``GET /userinfo`` contract."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("base_url must not be empty")
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
        )

    def fetch_userinfo(self, token: str) -> IdentityUserInfo | None:
        try:
            response = self._client.get(
                "/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.TimeoutException as exc:
            raise IdentityProviderTimeout("Identity service timed out") from exc
        except httpx.RequestError as exc:
            raise IdentityServiceUnavailable("Identity service is unreachable") from exc

        if response.status_code == HTTPStatus.UNAUTHORIZED:
            return None
        if response.status_code != HTTPStatus.OK:
            raise IdentityServiceUnavailable(
                f"Identity service returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise TypeError("userinfo must be a JSON object")
            subject = payload["sub"]
            student_id = payload["student_id"]
            email = payload["email"]
            affiliation = payload["affiliation"]
            expires_at_value = payload["exp"]
            if not isinstance(expires_at_value, str):
                raise TypeError("exp must be an ISO 8601 string")
            expires_at = datetime.fromisoformat(expires_at_value.replace("Z", "+00:00"))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise IdentityServiceUnavailable(
                "Identity service returned invalid userinfo"
            ) from exc
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(student_id, str)
            or not student_id
            or not isinstance(email, str)
            or not isinstance(affiliation, str)
            or affiliation not in {"student", "staff"}
            or expires_at.utcoffset() != timedelta(0)
            or expires_at <= datetime.now(timezone.utc)
        ):
            raise IdentityServiceUnavailable("Identity service returned invalid userinfo")
        return IdentityUserInfo(subject, student_id, email, affiliation, expires_at)

    def current_user(self, token: str) -> Student | None:
        userinfo = self.fetch_userinfo(token)
        if userinfo is None:
            return None
        student = store.get_student(userinfo.student_id)
        if student is None:
            student = Student(
                userinfo.student_id,
                userinfo.sub,
                userinfo.email,
                role=userinfo.affiliation,
            )
            store.add_student(student)
        else:
            student.email = userinfo.email
            student.role = userinfo.affiliation
        return student

    def close(self) -> None:
        self._client.close()


_default_identity_provider = UidIdentityProvider()
_identity_provider: IdentityProvider = _default_identity_provider


def set_identity_provider(provider: IdentityProvider) -> None:
    global _identity_provider
    _identity_provider = provider


def reset_identity_provider() -> None:
    set_identity_provider(_default_identity_provider)


def current_user(token: str) -> Student | None:
    return _identity_provider.current_user(token)
