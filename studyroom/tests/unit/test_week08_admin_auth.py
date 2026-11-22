"""Authorization and dispatch tests for admin.handle."""

from datetime import date
from unittest.mock import Mock

import pytest

from studyroom import admin

STAFF_ACTIONS = [
    ("staff_checkin", {"booking": "BK-test"}),
    ("add_room", {"code": "TEST", "capacity": "4"}),
    ("disable_room", {"code": "Α-1"}),
    ("unblock", {"student": "1001"}),
    ("report", {"week": "2026-11-04"}),
    ("load_calendar", {"path": "calendar.csv"}),
]

IDENTITIES = [
    ("student", "uid:1001"),
    ("staff", "uid:9001"),
    ("unknown", "uid:9999"),
    ("empty", ""),
    ("malformed", "bad-token"),
]


@pytest.mark.parametrize("action_case", STAFF_ACTIONS, ids=[item[0] for item in STAFF_ACTIONS])
@pytest.mark.parametrize("identity_case", IDENTITIES, ids=[item[0] for item in IDENTITIES])
def test_TC_UT_09_staff_actions_require_staff_token(
    action_case, identity_case, monkeypatch, now
):
    """TC-UT-09 · Each staff action rejects nonstaff and unresolved tokens."""
    action, params = action_case
    identity_name, token = identity_case
    check_in = Mock()
    unblock = Mock()
    report = Mock(return_value={})
    load_calendar = Mock(return_value=3)
    monkeypatch.setattr(admin.booking, "check_in", check_in)
    monkeypatch.setattr(admin.penalties, "unblock", unblock)
    monkeypatch.setattr(admin.reports, "weekly_occupancy", report)
    monkeypatch.setattr(admin.rules, "load_exam_calendar", load_calendar)

    result = admin.handle({"action": action, "token": token, **params}, now=now)

    if identity_name == "staff":
        assert result["ok"] is True
        if action == "staff_checkin":
            check_in.assert_called_once_with("BK-test", "9001", now=now, by_staff=True)
        elif action == "unblock":
            unblock.assert_called_once_with("1001")
        elif action == "report":
            report.assert_called_once_with(date(2026, 11, 2))
        elif action == "load_calendar":
            load_calendar.assert_called_once_with("calendar.csv")
    elif identity_name == "student":
        assert result == {"ok": False, "message": "Δεν επιτρέπεται"}
        check_in.assert_not_called()
        unblock.assert_not_called()
        report.assert_not_called()
        load_calendar.assert_not_called()
    else:
        assert result == {"ok": False, "message": "Άγνωστος χρήστης"}
        check_in.assert_not_called()
        unblock.assert_not_called()
        report.assert_not_called()
        load_calendar.assert_not_called()


def test_TC_UT_10_invalid_token_does_not_fall_back_to_legacy_user(now):
    """TC-UT-10 · A supplied token is resolved rather than bypassed by user."""
    result = admin.handle(
        {"action": "unblock", "token": "invalid", "user": "9001", "student": "1001"},
        now=now,
    )

    assert result == {"ok": False, "message": "Άγνωστος χρήστης"}
