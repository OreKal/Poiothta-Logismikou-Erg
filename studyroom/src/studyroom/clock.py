"""Injectable local clock used by time-dependent StudyRoom operations."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

Clock = Callable[[], datetime]


def _system_now() -> datetime:
    return datetime.now()  # noqa: DTZ005 - StudyRoom stores naive local times.


_clock: Clock = _system_now


def now() -> datetime:
    return _clock()


def set_clock(clock: Clock) -> None:
    global _clock
    _clock = clock


def reset_clock() -> None:
    set_clock(_system_now)
