from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
FUNDING_WINDOW = 3 * DAY
FUNDING_INTERVALS = {1, 2, 4, 8}


class DataError(ValueError):
    """A source response or local series cannot be used safely."""


def iso_utc(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise DataError("Invalid number") from exc
    if not number.is_finite():
        raise DataError("Non-finite number")
    return number


def midnight(day):
    return datetime.combine(day, time.min, UTC)


def utc_status(day, now):
    return "final" if now >= midnight(day + DAY) + HOUR else "provisional"


def etf_gate(day):
    return datetime.combine(day + DAY, time(1), ET)


def dates(start, end):
    for offset in range((end - start).days + 1):
        yield start + offset * DAY


def equity_gate(day):
    return datetime.combine(day, time(18), ET)
