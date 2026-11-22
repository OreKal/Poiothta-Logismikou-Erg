"""Σύνδεση με τον ιδρυματικό λογαριασμό (Σ11, Π10).

Στην έκδοση 0.1 η υπηρεσία ταυτοποίησης του ιδρύματος δεν είναι ακόμη
διαθέσιμη. Το token έχει τη μορφή "uid:<αριθμός μητρώου>" και γίνεται δεκτό
χωρίς έλεγχο. Η πραγματική σύνδεση έρχεται όταν δοθεί πρόσβαση στην υπηρεσία.
"""

from __future__ import annotations

from typing import Protocol

from . import store
from .models import Student


class IdentityProvider(Protocol):
    def current_user(self, token: str) -> Student | None: ...


class UidIdentityProvider:
    def current_user(self, token: str) -> Student | None:
        if not token or not token.startswith("uid:"):
            return None
        return store.get_student(token[4:])


_default_identity_provider = UidIdentityProvider()
_identity_provider: IdentityProvider = _default_identity_provider


def set_identity_provider(provider: IdentityProvider) -> None:
    global _identity_provider
    _identity_provider = provider


def reset_identity_provider() -> None:
    set_identity_provider(_default_identity_provider)


def current_user(token: str) -> Student | None:
    return _identity_provider.current_user(token)
