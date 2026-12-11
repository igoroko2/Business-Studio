"""Pure helpers for time-zone-aware analytics comparisons."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, Inexact, InvalidOperation, localcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

type AnalyticsBoundary = date | datetime


class AnalyticsWindowError(ValueError):
    """The requested analytics comparison window is invalid."""


@dataclass(frozen=True)
class ComparisonWindows:
    """Half-open current and previous windows in the entity field's native type."""

    current_start: AnalyticsBoundary
    current_end: AnalyticsBoundary
    previous_start: AnalyticsBoundary
    previous_end: AnalyticsBoundary
    timezone: str
    days: int


def comparison_windows(
    *,
    now: datetime,
    days: int,
    timezone_name: str,
    date_only: bool,
) -> ComparisonWindows:
    """Build adjacent windows over calendar days in an IANA time zone.

    Date fields compare complete local dates, including today. Datetime fields
    compare equal-length ranges in local wall time ending at ``now``. Boundaries
    for datetime fields are converted to UTC before they reach the database.
    """
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
        raise AnalyticsWindowError("Okres porównania musi wynosić od 1 do 366 dni.")
    if not timezone_name or len(timezone_name) > 64:
        raise AnalyticsWindowError("Strefa czasowa musi być niepustą nazwą IANA.")
    if now.tzinfo is None or now.utcoffset() is None:
        raise AnalyticsWindowError("Czas odniesienia musi zawierać strefę czasową.")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise AnalyticsWindowError("Nieznana strefa czasowa IANA.") from error

    local_now = now.astimezone(zone)
    if date_only:
        current_end = local_now.date() + timedelta(days=1)
        current_start = current_end - timedelta(days=days)
        previous_end = current_start
        previous_start = previous_end - timedelta(days=days)
        return ComparisonWindows(
            current_start=current_start,
            current_end=current_end,
            previous_start=previous_start,
            previous_end=previous_end,
            timezone=timezone_name,
            days=days,
        )

    current_end = now.astimezone(UTC)
    current_start = (local_now - timedelta(days=days)).astimezone(UTC)
    previous_end = current_start
    previous_start = (local_now - timedelta(days=2 * days)).astimezone(UTC)
    return ComparisonWindows(
        current_start=current_start,
        current_end=current_end,
        previous_start=previous_start,
        previous_end=previous_end,
        timezone=timezone_name,
        days=days,
    )


def _decimal(value: int | str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise AnalyticsWindowError("Agregat analityczny nie jest prawidłową liczbą.") from error
    if not result.is_finite():
        raise AnalyticsWindowError("Agregat analityczny nie jest liczbą skończoną.")
    return result


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def comparison_change(
    current: int | str,
    previous: int | str,
) -> tuple[str, str | None]:
    """Return exact delta and a percentage rounded half-up to two decimals.

    Percent change uses the absolute previous value as its denominator so the
    sign follows the direction of change for negative-valued metrics too. A
    zero baseline has no defined percentage and returns ``None``.
    """
    current_value = _decimal(current)
    previous_value = _decimal(previous)
    delta = current_value - previous_value
    if previous_value == 0:
        return _decimal_text(delta), None
    with localcontext() as context:
        context.prec = 50
        percent = (delta / abs(previous_value) * Decimal(100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    return _decimal_text(delta), _decimal_text(percent)


FORMULA_OPERATORS = ("add", "subtract", "multiply", "divide", "percent")
MAX_FORMULA_SCALE = 10
FORMULA_PRECISION = 60


def formula_value(
    operator: str, left: int | str, right: int | str, *, scale: int = 2
) -> tuple[str | None, str | None]:
    """Combine two server-side aggregates into one computed metric.

    Returns ``(value, reason)``. ``add``/``subtract``/``multiply`` must be
    representable in ``FORMULA_PRECISION`` significant digits; a result that
    would be rounded is rejected instead of returned as if exact. ``divide`` and
    ``percent`` (left / right * 100) are rounded half-up to ``scale`` decimal
    places; a zero denominator yields ``(None, "division_by_zero")``.
    """
    if operator not in FORMULA_OPERATORS:
        raise AnalyticsWindowError("Wybrano niedozwolony operator metryki.")
    if type(scale) is not int or not 0 <= scale <= MAX_FORMULA_SCALE:
        raise AnalyticsWindowError("Liczba miejsc po przecinku metryki jest nieprawidłowa.")
    left_value = _decimal(left)
    right_value = _decimal(right)
    try:
        with localcontext() as context:
            context.prec = FORMULA_PRECISION
            if operator in {"add", "subtract", "multiply"}:
                context.traps[Inexact] = True
                if operator == "add":
                    return _decimal_text(left_value + right_value), None
                if operator == "subtract":
                    return _decimal_text(left_value - right_value), None
                return _decimal_text(left_value * right_value), None
            if right_value == 0:
                return None, "division_by_zero"
            result = left_value / right_value
            if operator == "percent":
                result *= Decimal(100)
            quantum = Decimal(1).scaleb(-scale)
            return _decimal_text(result.quantize(quantum, rounding=ROUND_HALF_UP)), None
    except (Inexact, InvalidOperation) as error:
        raise AnalyticsWindowError(
            "Wynik metryki przekracza dokładność obliczeń (60 cyfr znaczących)."
        ) from error
