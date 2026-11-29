"""HTTP API for the StudyRoom mobile application."""

from __future__ import annotations

# FastAPI dependencies are intentionally declared through Depends defaults.
# ruff: noqa: B008

from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from . import auth, booking, clock, store, waitlist
from .models import Booking, Student

app = FastAPI(title="StudyRoom API")
_bearer = HTTPBearer(auto_error=False)


class BookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room: StrictStr
    start: datetime
    hours: StrictInt = 1
    members: list[StrictStr] = Field(default_factory=list)

    @field_validator("start")
    @classmethod
    def require_local_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is not None and value.utcoffset() is not None:
            raise ValueError("start must be a local datetime without a timezone")
        return value


class BookingResponse(BaseModel):
    id: str
    room: str
    start: datetime
    hours: int
    status: str


class StatusResponse(BaseModel):
    id: str
    status: str


def get_now() -> datetime:
    """Injectable current time used by every time-dependent API operation."""
    return clock.now()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Student:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user = auth.current_user(credentials.credentials)
    except auth.IdentityServiceUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity service unavailable",
        ) from exc
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _booking_response(item: Booking) -> BookingResponse:
    return BookingResponse(
        id=item.id,
        room=item.room_code,
        start=item.start,
        hours=item.hours,
        status=item.status,
    )


def _conflict(exc: booking.BookingError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@app.post("/bookings", response_model=BookingResponse, status_code=status.HTTP_201_CREATED)
def create_booking_endpoint(
    request: BookingRequest,
    user: Student = Depends(get_current_user),
    now: datetime = Depends(get_now),
) -> BookingResponse:
    try:
        created = booking.create_booking(
            user.id,
            request.room,
            request.start,
            request.hours,
            request.members,
            now=now,
        )
    except booking.BookingError as exc:
        raise _conflict(exc) from exc
    return _booking_response(created)


@app.get("/bookings", response_model=list[BookingResponse])
def list_bookings_endpoint(
    user: Student = Depends(get_current_user),
    now: datetime = Depends(get_now),
) -> list[BookingResponse]:
    return [_booking_response(item) for item in booking.my_bookings(user.id, now=now)]


@app.delete("/bookings/{booking_id}", response_model=StatusResponse)
def cancel_booking_endpoint(
    booking_id: str,
    user: Student = Depends(get_current_user),
    now: datetime = Depends(get_now),
) -> StatusResponse:
    item = store.get_booking(booking_id)
    if item is None or item.student_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    try:
        cancelled = booking.cancel_booking(booking_id, user.id, now=now)
    except booking.BookingError as exc:
        raise _conflict(exc) from exc
    return StatusResponse(id=cancelled.id, status=cancelled.status)


@app.post("/bookings/{booking_id}/checkin", response_model=StatusResponse)
def checkin_endpoint(
    booking_id: str,
    user: Student = Depends(get_current_user),
    now: datetime = Depends(get_now),
) -> StatusResponse:
    if store.get_booking(booking_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    try:
        checked_in = booking.check_in(booking_id, user.id, now=now)
    except booking.BookingError as exc:
        raise _conflict(exc) from exc
    return StatusResponse(id=checked_in.id, status=checked_in.status)


@app.post("/waitlist", response_model=StatusResponse, status_code=status.HTTP_201_CREATED)
def join_waitlist_endpoint(
    request: BookingRequest,
    user: Student = Depends(get_current_user),
    now: datetime = Depends(get_now),
) -> StatusResponse:
    try:
        entry = waitlist.join(
            user.id,
            request.room,
            request.start,
            request.hours,
            request.members,
            now=now,
        )
    except booking.BookingError as exc:
        raise _conflict(exc) from exc
    return StatusResponse(id=entry.id, status=entry.status)


@app.delete("/waitlist/{entry_id}", response_model=StatusResponse)
def leave_waitlist_endpoint(
    entry_id: str,
    user: Student = Depends(get_current_user),
) -> StatusResponse:
    entry = waitlist.get_entry(entry_id)
    if entry is None or entry.student_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Waitlist entry not found",
        )
    try:
        left = waitlist.leave(entry_id, user.id)
    except booking.BookingError as exc:
        raise _conflict(exc) from exc
    return StatusResponse(id=left.id, status=left.status)
