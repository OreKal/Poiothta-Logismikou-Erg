"""Λίστα αναμονής για αίθουσες μελέτης."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import booking, clock, notify, store
from .booking import BookingError


_entry_ids = itertools.count(1)


@dataclass
class WaitlistEntry:
    student_id: str
    room_code: str
    start: datetime
    hours: int
    members: list[str]
    created_at: datetime
    id: str = field(default_factory=lambda: f"WL-{next(_entry_ids):05d}")
    booking_id: str | None = None
    status: str = "waiting"


_ENTRIES: dict[str, WaitlistEntry] = {}


def _cutoff_reached(start, now):
    return start - now <= timedelta(minutes=30)


def join(student_id, room_code, start, hours=1, members=None, now=None):
    if now is None:
        now = clock.now()
    members = list(members or [])
    error = booking.validate_booking(
        student_id,
        room_code,
        start,
        hours,
        members,
        now,
        ignore_room_conflict=True,
    )
    if error:
        raise BookingError(error)
    if _cutoff_reached(start, now):
        raise BookingError("Δεν γίνονται δεκτές εγγραφές αναμονής στα τελευταία 30 λεπτά")
    if any(
        entry.status == "waiting"
        and entry.student_id == student_id
        and entry.room_code == room_code
        and entry.start == start
        for entry in _ENTRIES.values()
    ):
        raise BookingError("Υπάρχει ήδη εγγραφή αναμονής για αυτή την αίθουσα και ώρα")
    room_is_booked = any(
        current.is_live() and current.overlaps(start, start + timedelta(hours=hours))
        for current in store.bookings_for_room(room_code, start.date())
    )
    if not room_is_booked:
        raise BookingError("Η αίθουσα είναι ελεύθερη· κάντε κράτηση")
    waiting_count = sum(
        entry.student_id == student_id and entry.status == "waiting"
        for entry in _ENTRIES.values()
    )
    if waiting_count >= 3:
        raise BookingError("Δεν μπορείτε να έχετε περισσότερες από 3 εγγραφές αναμονής")
    entry = WaitlistEntry(student_id, room_code, start, hours, members, now)
    _ENTRIES[entry.id] = entry
    return entry


def reset():
    _ENTRIES.clear()


def entries(room_code, day):
    return [
        entry
        for entry in _ENTRIES.values()
        if entry.room_code == room_code and entry.start.date() == day
    ]


def get_entry(entry_id: str) -> WaitlistEntry | None:
    return _ENTRIES.get(entry_id)


def leave(entry_id, student_id, now=None):
    entry = _ENTRIES.get(entry_id)
    if entry is None or entry.student_id != student_id or entry.status != "waiting":
        raise BookingError("Η εγγραφή αναμονής δεν βρέθηκε ή δεν είναι ενεργή")
    entry.status = "left"
    return entry


def expire(now=None):
    if now is None:
        now = clock.now()
    expired = []
    for entry in _ENTRIES.values():
        if entry.status == "waiting" and _cutoff_reached(entry.start, now):
            entry.status = "expired"
            expired.append(entry)
    return expired


def promote(room_code, day, now):
    for entry in entries(room_code, day):
        if entry.status != "waiting":
            continue
        if _cutoff_reached(entry.start, now):
            entry.status = "expired"
            continue
        if any(
            current.is_live()
            and current.overlaps(entry.start, entry.start + timedelta(hours=entry.hours))
            for current in store.bookings_for_room(room_code, day)
        ):
            continue
        error = booking.validate_booking(
            entry.student_id,
            entry.room_code,
            entry.start,
            entry.hours,
            entry.members,
            now,
        )
        if error:
            entry.status = "expired"
            notify.send_waitlist_expired(store.get_student(entry.student_id), error)
            continue
        try:
            promoted = booking.create_booking(
                entry.student_id,
                entry.room_code,
                entry.start,
                entry.hours,
                entry.members,
                now,
                from_waitlist=True,
            )
        except BookingError:
            if any(
                current.is_live()
                and current.overlaps(entry.start, entry.start + timedelta(hours=entry.hours))
                for current in store.bookings_for_room(room_code, day)
            ):
                continue
            raise
        entry.booking_id = promoted.id
        entry.status = "booked"


def cancel_student_entries(student_id):
    for entry in _ENTRIES.values():
        if entry.student_id == student_id and entry.status == "waiting":
            entry.status = "cancelled"
