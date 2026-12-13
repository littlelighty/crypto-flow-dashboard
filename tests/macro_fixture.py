"""Synthetic test data. No market quotes are embedded in this fixture."""
from datetime import date, datetime, time

from flowdash.calendar import is_trading_day
from flowdash.macro_config import TICKERS
from flowdash.model import ET, dates

NOW = datetime(2026, 12, 11, 19, tzinfo=ET)
DAYS = [d for d in dates(date(2025, 12, 12), NOW.date()) if is_trading_day(d)]


def chart(ticker="ARCC"):
    stamps = [int(datetime.combine(day, time(9, 30), ET).timestamp()) for day in DAYS]
    offset = TICKERS.index(ticker) + 1
    values = [5000.12345 + offset * (i + 1) for i in range(len(stamps))]
    return {"chart": {"error": None, "result": [{
        "meta": {"currency": "USD", "symbol": ticker, "exchangeTimezoneName": ET.key},
        "timestamp": stamps, "events": {},
        "indicators": {"quote": [{"close": values.copy()}], "adjclose": [{"adjclose": values}]},
    }]}}
