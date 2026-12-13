import json
from datetime import date
from pathlib import Path

from .model import DAY, ET, equity_gate, etf_gate

DIRECTORY = Path(__file__).parent
FIRST_YEAR = 2024
LAST_YEAR = 2030


def _closures(filename):
    return {date.fromisoformat(value) for value in json.loads((DIRECTORY / filename).read_text())}


CLOSURES = _closures("nyse_holidays.json") | _closures("nyse_extra_closures.json")


def calendar_known(day):
    return FIRST_YEAR <= day.year <= LAST_YEAR


def is_trading_day(day):
    return calendar_known(day) and day.weekday() < 5 and day not in CLOSURES


def previous_trading_day(day):
    day -= DAY
    while calendar_known(day) and not is_trading_day(day):
        day -= DAY
    return day if calendar_known(day) else None


def expected_etf_date(now):
    eastern = now.astimezone(ET)
    day = previous_trading_day(eastern.date())
    if day and eastern < etf_gate(day):
        day = previous_trading_day(day)
    return day


def expected_equity_date(now):
    day = now.astimezone(ET).date()
    if not calendar_known(day):
        return None
    if is_trading_day(day) and now >= equity_gate(day):
        return day
    return previous_trading_day(day)
