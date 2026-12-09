"""Deterministic tests for period boundaries and metric comparisons."""

from datetime import UTC, datetime

import pytest

from runtime.analytics import AnalyticsWindowError, comparison_change, comparison_windows
from runtime.records import _safe_analytics_value


def test_date_windows_use_complete_calendar_days_in_requested_timezone():
    now = datetime(2026, 3, 30, 10, 0, tzinfo=UTC)

    windows = comparison_windows(
        now=now,
        days=7,
        timezone_name="Europe/Warsaw",
        date_only=True,
    )

    assert windows.current_start.isoformat() == "2026-03-24"
    assert windows.current_end.isoformat() == "2026-03-31"
    assert windows.previous_start.isoformat() == "2026-03-17"
    assert windows.previous_end.isoformat() == "2026-03-24"


def test_datetime_windows_align_local_clock_across_daylight_saving_transition():
    now = datetime(2026, 3, 30, 10, 0, tzinfo=UTC)

    windows = comparison_windows(
        now=now,
        days=7,
        timezone_name="Europe/Warsaw",
        date_only=False,
    )

    assert windows.current_start.isoformat() == "2026-03-23T11:00:00+00:00"
    assert windows.current_end.isoformat() == "2026-03-30T10:00:00+00:00"
    assert windows.previous_start.isoformat() == "2026-03-16T11:00:00+00:00"
    assert windows.previous_end == windows.current_start


@pytest.mark.parametrize(
    ("days", "timezone_name", "now"),
    [
        (0, "UTC", datetime(2026, 1, 1, tzinfo=UTC)),
        (367, "UTC", datetime(2026, 1, 1, tzinfo=UTC)),
        (7, "Not/A-Timezone", datetime(2026, 1, 1, tzinfo=UTC)),
        (7, "UTC", datetime(2026, 1, 1)),
    ],
)
def test_invalid_window_configuration_is_rejected(days, timezone_name, now):
    with pytest.raises(AnalyticsWindowError):
        comparison_windows(
            now=now,
            days=days,
            timezone_name=timezone_name,
            date_only=False,
        )


def test_comparison_change_is_exact_and_uses_half_up_two_decimal_percentage():
    assert comparison_change("12345678901234.0000", "12345678901224.0000") == (
        "10.0000",
        "0.00",
    )
    assert comparison_change("1.0001", "1.0000") == ("0.0001", "0.01")
    assert comparison_change("-90", "-100") == ("10", "10.00")


def test_zero_previous_value_has_no_percentage():
    assert comparison_change("12.50", 0) == ("12.50", None)
    assert comparison_change(0, 0) == ("0", None)


def test_analytics_json_keeps_integers_exact_beyond_javascript_safe_range():
    assert _safe_analytics_value(9_007_199_254_740_991) == 9_007_199_254_740_991
    assert _safe_analytics_value(9_007_199_254_740_992) == "9007199254740992"
    assert _safe_analytics_value(-9_007_199_254_740_992) == "-9007199254740992"
