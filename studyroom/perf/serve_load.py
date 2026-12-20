"""Περιβάλλον load test για το StudyRoom (Εβδομάδα 11).

Εκτέλεση από τη ρίζα του αποθετηρίου:

    python studyroom/perf/serve_load.py --users 700
    python studyroom/perf/serve_load.py --users 700 --start 2026-12-13T19:59:50 \
           --metrics studyroom/perf/results/metrics.csv \
           --dump studyroom/perf/results/bookings.json

Το --duration είναι προαιρετικό και προορίζεται για αυτοματοποιημένες
μετρήσεις: μετά τη διάρκειά του ο εξυπηρετητής τερματίζει κανονικά και γράφει
το dump.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import psutil
import uvicorn

from studyroom import auth, clock, rules, seed, store
from studyroom.api import app
from studyroom.models import Student


def moving_clock(start: datetime):
    t0 = time.monotonic()
    return lambda: start + timedelta(seconds=time.monotonic() - t0)


def jitter(ms: int) -> None:
    if ms:
        time.sleep(ms / 1000 * random.uniform(0.8, 1.2))


class SlowUidIdentityProvider(auth.UidIdentityProvider):
    """Το test token uid:<ΑΜ> με καθυστέρηση υπηρεσίας ταυτοποίησης."""

    def __init__(self, ms: int) -> None:
        self.ms = ms

    def current_user(self, token: str):
        jitter(self.ms)
        return super().current_user(token)


def slow_store_writes(ms: int) -> None:
    original = store.add_booking

    def add_booking(item):
        jitter(ms)
        return original(item)

    store.add_booking = add_booking


def sample(path: str, stop: threading.Event) -> None:
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(None)
    psutil.cpu_percent(None)
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            ["t", "now", "process_cpu_cores", "host_cpu_percent", "rss_mb", "bookings"]
        )
        t0 = time.monotonic()
        while not stop.wait(2):
            writer.writerow(
                [
                    round(time.monotonic() - t0, 1),
                    clock.now().isoformat(timespec="seconds"),
                    round(proc.cpu_percent(None) / 100, 3),
                    psutil.cpu_percent(None),
                    round(proc.memory_info().rss / 2**20, 1),
                    len(store.all_bookings()),
                ]
            )
            file.flush()


def dump(path: str) -> None:
    rows = []
    for booking in store.all_bookings():
        student = store.get_student(booking.student_id)
        rows.append(
            {
                "id": booking.id,
                "student": booking.student_id,
                "room": booking.room_code,
                "start": booking.start.isoformat(),
                "hours": booking.hours,
                "members": list(booking.members),
                "status": booking.status,
                "created_at": (
                    booking.created_at.isoformat() if booking.created_at else None
                ),
                "accessibility": bool(student and student.accessibility),
            }
        )
    with open(path, "w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=1)
    print(f"Dumped {len(rows)} bookings to {path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=700)
    parser.add_argument("--start", default="2026-12-13T19:59:50")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--metrics", default="studyroom/perf/results/metrics.csv")
    parser.add_argument("--dump", default="studyroom/perf/results/bookings.json")
    parser.add_argument("--auth-ms", type=int, default=0)
    parser.add_argument("--store-ms", type=int, default=0)
    parser.add_argument(
        "--duration",
        type=float,
        default=0,
        help="optional graceful shutdown after N seconds",
    )
    args = parser.parse_args()
    if args.users < 1 or args.auth_ms < 0 or args.store_ms < 0 or args.duration < 0:
        parser.error("users must be positive and delays/duration must be non-negative")
    try:
        start = datetime.fromisoformat(args.start)
    except ValueError as exc:
        parser.error(f"invalid --start value: {exc}")

    for path in (args.metrics, args.dump):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    store.reset()
    seed.load()
    rules.load_exam_calendar(
        str(Path(__file__).resolve().parents[1] / "data" / "exams_2026_27.csv")
    )
    for index in range(args.users):
        student_id = str(2001 + index)
        store.add_student(
            Student(student_id, f"Φοιτητής {student_id}", f"{student_id}@uni.example.edu")
        )
    clock.set_clock(moving_clock(start))
    auth.set_identity_provider(SlowUidIdentityProvider(args.auth_ms))
    if args.store_ms:
        slow_store_writes(args.store_ms)

    stop = threading.Event()
    threading.Thread(target=sample, args=(args.metrics, stop), daemon=True).start()
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=args.port,
            workers=1,
            log_level="warning",
        )
    )

    if args.duration:
        def stop_after_duration() -> None:
            if not stop.wait(args.duration):
                server.should_exit = True

        threading.Thread(target=stop_after_duration, daemon=True).start()

    print(
        f"users={args.users} start={args.start} auth_ms={args.auth_ms} "
        f"store_ms={args.store_ms} http://127.0.0.1:{args.port}"
    )
    try:
        server.run()
    finally:
        stop.set()
        dump(args.dump)


if __name__ == "__main__":
    main()
