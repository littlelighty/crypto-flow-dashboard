"""Validate one Yahoo chart snapshot before it can replace a cached series."""
from collections import Counter
from datetime import datetime

from .. import macro_config as config
from ..calendar import is_trading_day, previous_trading_day
from ..model import ET, DataError, decimal, equity_gate, iso_utc

URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
PARAMS = {"range": "1y", "interval": "1d", "events": "div,splits"}


def chart_url(ticker):
    if ticker not in config.TICKERS:
        raise DataError("Invalid Yahoo symbol")
    return URL + ticker


def fetch(client, ticker):
    return client.json(chart_url(ticker), PARAMS)


def bar_status(day, now):
    return "final" if now >= equity_gate(day) else "partial"


def _validate_positive(value):
    if decimal(value) <= 0:
        raise DataError("Invalid Yahoo number")


def _bars(result, now, warn):
    stamps = result.get("timestamp")
    if not stamps:
        raise DataError("Empty Yahoo chart")
    indicators = result["indicators"]
    closes = indicators["quote"][0]["close"]
    adjusted = indicators["adjclose"][0]["adjclose"]
    if not all(isinstance(values, list) for values in (stamps, closes, adjusted)):
        raise DataError("Malformed Yahoo arrays")
    if not len(stamps) == len(closes) == len(adjusted):
        raise DataError("Mismatched Yahoo arrays")
    last = datetime.fromtimestamp(stamps[-1], ET).date()
    bars = {}
    invalid_tail = False
    previous = previous_day = None
    today = now.astimezone(ET).date()
    for stamp, close, adj in zip(stamps, closes, adjusted):
        day = datetime.fromtimestamp(stamp, ET).date()
        if day > today or (previous is not None and stamp < previous):
            raise DataError("Invalid Yahoo timestamp")
        if previous_day == day:
            if day != last:
                raise DataError("Duplicate historical bar")
            warn("macro_duplicate_bar", date=str(day))
        previous, previous_day = stamp, day
        if close is None and adj is None:
            continue
        if not is_trading_day(day):
            raise DataError("macro_bar_on_closure")
        # A null intraday tail must never erase an earlier complete pair.
        if close is None or adj is None:
            continue
        try:
            _validate_positive(close)
            _validate_positive(adj)
        except DataError:
            if day != last:
                raise
            invalid_tail = True
            continue
        bars[day] = {"date": str(day), "status": bar_status(day, now),
                     "close": close, "adjclose": adj}
    if invalid_tail and last not in bars:
        raise DataError("Invalid Yahoo number")
    if not bars:
        raise DataError("Empty Yahoo chart")
    return bars


def _events(events, key, fields):
    result = []
    for event in events.get(key, {}).values():
        day = datetime.fromtimestamp(event["date"], ET).date()
        for field in fields:
            _validate_positive(event[field])
        result.append({"date": day, **{field: event[field] for field in fields}})
    return sorted(result, key=lambda event: event["date"])


def _validate_adjustments(bars, dividends, splits, warn):
    amounts = Counter()
    for event in dividends:
        amounts[event["date"]] += decimal(event["amount"])
    split_ratios = {s["date"]: decimal(s["denominator"]) / decimal(s["numerator"]) for s in splits}
    final = {d: row for d, row in bars.items() if row["status"] == "final"}
    for day in sorted(amounts.keys() | split_ratios.keys()):
        if day not in final or previous_trading_day(day) not in final:
            warn("macro_event_unverified", date=str(day))
    for day, row in final.items():
        before = final.get(previous_trading_day(day))
        if not before:
            continue
        close_ratio = decimal(row["close"]) / decimal(before["close"])
        adj_ratio = decimal(row["adjclose"]) / decimal(before["adjclose"])
        if day in split_ratios:
            split = split_ratios[day]
            tolerance = min(config.SPLIT_TOL, abs(1 - split) / (2 * split))
            if split != 1 and any(abs(r / split - 1) <= tolerance for r in (close_ratio, adj_ratio)):
                raise DataError("macro_split_unadjusted")
            if day in amounts:
                warn("macro_event_unverified", date=str(day))
        elif day in amounts:
            # (adj/close)[prev] / (adj/close)[day], independent of market direction.
            yield_fraction = amounts[day] / decimal(before["close"])
            tolerance = min(config.DIV_FACTOR_TOL, yield_fraction / 4)
            if yield_fraction >= 1 or abs(close_ratio / adj_ratio - (1 - yield_fraction)) > tolerance:
                raise DataError("macro_dividend_unadjusted")
        if abs(adj_ratio - 1) > config.JUMP_THRESHOLD:
            raise DataError("macro_suspect_jump")


def parse(payload, ticker, now, warn):
    try:
        chart = payload["chart"]
        if chart.get("error") or not chart.get("result"):
            code = (chart.get("error") or {}).get("code")
            raise DataError("Yahoo Not Found" if code == "Not Found" else "Yahoo chart error")
        result = chart["result"][0]
        meta = result["meta"]
        if (meta["symbol"] != ticker or meta["currency"] != "USD"
                or meta["exchangeTimezoneName"] != ET.key or meta.get("dataGranularity", "1d") != "1d"):
            raise DataError("Unexpected Yahoo metadata")
        bars = _bars(result, now, warn)
        events = result.get("events", {})
        dividends = _events(events, "dividends", ("amount",))
        splits = _events(events, "splits", ("numerator", "denominator"))
        _validate_adjustments(bars, dividends, splits, warn)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise DataError("Malformed Yahoo chart") from exc
    rows = list(bars.values())
    if rows[-1]["status"] == "partial":
        warn("macro_partial_bar", date=rows[-1]["date"])
    for event in dividends + splits:
        event["date"] = str(event["date"])
    return {"fetched_utc": iso_utc(now), "basis_first_date": rows[0]["date"],
            "rows": rows, "dividends": dividends, "splits": splits}
