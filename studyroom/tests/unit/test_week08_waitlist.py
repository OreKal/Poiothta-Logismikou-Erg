from datetime import datetime

import pytest

from studyroom import waitlist
from studyroom.booking import BookingError


def test_join_rejects_when_room_is_free(now):
    with pytest.raises(BookingError, match="ελεύθερη"):
        waitlist.join(
            "1001",
            "Α-1",
            datetime(2026, 11, 4, 10, 0),
            now=now,
        )
