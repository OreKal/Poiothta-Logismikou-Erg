"""Έλεγχος ορθότητας κρατήσεων μετά από load test."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

LIVE = {"active", "checked_in"}
ROOM_CAPACITIES = {"Α-1": 2, "Α-2": 2, "Β-1": 4, "Β-2": 4, "Γ-1": 6, "Α-ΙΣ": 4}


def load_exam_periods(path: str) -> list[tuple[date, date]]:
    with open(path, newline="", encoding="utf-8") as file:
        return [
            (date.fromisoformat(row["start"]), date.fromisoformat(row["end"]))
            for row in csv.DictReader(file)
        ]


def load_bookings(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError("booking dump must contain a JSON array")
    rows = []
    for row in data:
        if row.get("status") in LIVE:
            row["s"] = datetime.fromisoformat(row["start"])
            row["e"] = row["s"] + timedelta(hours=row["hours"])
            rows.append(row)
    return rows


def overlapping_pairs(group: list[dict]) -> list[tuple[str, str]]:
    ordered = sorted(group, key=lambda row: row["s"])
    pairs = []
    for index, first in enumerate(ordered):
        for second in ordered[index + 1 :]:
            if second["s"] >= first["e"]:
                break
            pairs.append((first["id"], second["id"]))
    return pairs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dump", nargs="?", default="studyroom/perf/results/bookings.json")
    parser.add_argument(
        "--exam-calendar",
        default=str(
            Path(__file__).resolve().parents[1] / "data" / "exams_2026_27.csv"
        ),
    )
    args = parser.parse_args()
    try:
        rows = load_bookings(args.dump)
        exam_periods = load_exam_periods(args.exam_calendar)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    by_room: dict[str, list[dict]] = defaultdict(list)
    by_student: dict[str, list[dict]] = defaultdict(list)
    daily_hours: dict[tuple[str, date], int] = defaultdict(int)
    accessibility: dict[str, bool] = {}
    problems = []
    for row in rows:
        by_room[row["room"]].append(row)
        by_student[row["student"]].append(row)
        key = (row["student"], row["s"].date())
        daily_hours[key] += row["hours"]
        accessibility[row["student"]] = accessibility.get(row["student"], False) or bool(
            row.get("accessibility", False)
        )
        capacity = ROOM_CAPACITIES.get(row["room"])
        if capacity is None:
            problems.append(f"unknown room {row['room']} in booking {row['id']}")
        elif len(row.get("members", [])) + 1 > capacity:
            problems.append(f"room capacity exceeded in booking {row['id']}")

    for room, group in by_room.items():
        problems.extend(
            f"room {room}: bookings {first} and {second} overlap"
            for first, second in overlapping_pairs(group)
        )
    for student_id, group in by_student.items():
        problems.extend(
            f"student {student_id}: bookings {first} and {second} overlap"
            for first, second in overlapping_pairs(group)
        )
    for (student_id, day), hours in daily_hours.items():
        is_exam = any(start <= day <= end for start, end in exam_periods)
        limit = 3 if is_exam or accessibility.get(student_id, False) else 2
        if hours > limit:
            problems.append(
                f"student {student_id}: {hours} hours on {day} (limit {limit})"
            )

    print(f"{len(rows)} active bookings, {len(problems)} invariant violations")
    for problem in problems:
        print(f"  {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
