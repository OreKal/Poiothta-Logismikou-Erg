"""Μοντέλο φορτίου Ε11 βάσει της πιλοτικής κίνησης της Κυριακής."""

from __future__ import annotations

import itertools
import os
import random
from datetime import datetime, timedelta
from http import HTTPStatus

from locust import HttpUser, between, task

ROOMS = ["Α-1", "Α-2", "Β-1", "Β-2", "Γ-1"]
SATURDAY_INDEX = 5
BOOKING_MONDAY = datetime.fromisoformat(
    os.environ.get("STUDYROOM_BOOKING_MONDAY", "2026-12-14")
)
_student_ids = itertools.count(2001)


def booking_start() -> str:
    day = random.randint(0, SATURDAY_INDEX)
    booking_day = BOOKING_MONDAY + timedelta(days=day)
    start_hour = (
        random.randint(10, 17)
        if day == SATURDAY_INDEX
        else random.randint(8, 21)
    )
    return booking_day.replace(hour=start_hour).isoformat()


class Student(HttpUser):
    wait_time = between(38, 48)

    def on_start(self) -> None:
        student_id = next(_student_ids)
        self.headers = {"Authorization": f"Bearer uid:{student_id}"}
        self.booking_ids: list[str] = []

    @task(718)
    def create_booking(self) -> None:
        body = {
            "room": random.choice(ROOMS),
            "start": booking_start(),
            "hours": 1,
        }
        with self.client.post(
            "/bookings",
            headers=self.headers,
            json=body,
            name="POST /bookings",
            catch_response=True,
        ) as response:
            if response.status_code == HTTPStatus.CONFLICT:
                response.success()
            elif response.status_code == HTTPStatus.CREATED:
                try:
                    self.booking_ids.append(response.json()["id"])
                except (KeyError, ValueError):
                    response.failure("201 response did not contain a booking id")
            else:
                response.failure(f"unexpected HTTP {response.status_code}")

    @task(602)
    def list_bookings(self) -> None:
        with self.client.get(
            "/bookings",
            headers=self.headers,
            name="GET /bookings",
            catch_response=True,
        ) as response:
            if response.status_code != HTTPStatus.OK:
                response.failure(f"unexpected HTTP {response.status_code}")

    @task(115)
    def join_waitlist(self) -> None:
        body = {
            "room": random.choice(ROOMS),
            "start": booking_start(),
            "hours": 1,
        }
        with self.client.post(
            "/waitlist",
            headers=self.headers,
            json=body,
            name="POST /waitlist",
            catch_response=True,
        ) as response:
            if response.status_code == HTTPStatus.CONFLICT:
                response.success()
            elif response.status_code != HTTPStatus.CREATED:
                response.failure(f"unexpected HTTP {response.status_code}")

    @task(35)
    def cancel_booking(self) -> None:
        if not self.booking_ids:
            return
        booking_id = random.choice(self.booking_ids)
        with self.client.delete(
            f"/bookings/{booking_id}",
            headers=self.headers,
            name="DELETE /bookings",
            catch_response=True,
        ) as response:
            if response.status_code == HTTPStatus.OK:
                self.booking_ids.remove(booking_id)
            else:
                response.failure(f"unexpected HTTP {response.status_code}")
