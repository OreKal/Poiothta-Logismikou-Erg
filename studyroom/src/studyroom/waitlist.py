"""Λίστα αναμονής για αίθουσες μελέτης."""

from __future__ import annotations

from .booking import BookingError, validate_booking


def join(student_id, room_code, start, hours=1, members=None, now=None):
    error = validate_booking(student_id, room_code, start, hours, members or [], now)
    if error is None:
        raise BookingError("Η αίθουσα είναι ελεύθερη· κάντε κράτηση")
    raise BookingError(error)
