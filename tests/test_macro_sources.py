from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest

from flowdash.calendar import expected_equity_date, previous_trading_day
from flowdash.model import ET, DataError, equity_gate
from flowdash.sources import yahoo_chart as yahoo
from macro_fixture import DAYS, NOW, chart


@pytest.mark.parametrize("day,hour", [
    ("2026-03-06", 23), ("2026-03-09", 22), ("2026-10-30", 22),
    ("2026-11-02", 23), ("2026-11-27", 23), ("2026-12-24", 23),
])
def test_gate(day, hour):
    day = date.fromisoformat(day)
    gate = equity_gate(day)
    assert gate.astimezone(UTC).hour == hour
    assert expected_equity_date(gate - timedelta(seconds=1)) == previous_trading_day(day)
    assert expected_equity_date(gate) == day


def test_holiday_and_unknown_year():
    assert expected_equity_date(datetime(2031, 1, 1, tzinfo=ET)) is None
    assert expected_equity_date(datetime(2026, 11, 26, 19, tzinfo=ET)) == date(2026, 11, 25)
    assert expected_equity_date(datetime(2026, 11, 29, tzinfo=ET)) == date(2026, 11, 27)


def parse(data, warn=None, now=NOW):
    return yahoo.parse(data, "ARCC", now, warn or Mock())


@pytest.fixture
def sample():
    data = chart()
    result = data["chart"]["result"][0]
    return data, result, result["indicators"]["quote"][0]["close"], result["indicators"]["adjclose"][0]["adjclose"]


def test_fetch():
    client = Mock()
    yahoo.fetch(client, "IEI")
    client.json.assert_called_once_with(yahoo.URL + "IEI", yahoo.PARAMS)
    with pytest.raises(DataError):
        yahoo.chart_url("../x")


@pytest.mark.parametrize("field", ["symbol", "currency", "exchangeTimezoneName", "dataGranularity"])
def test_meta(sample, field):
    data, r, *_ = sample
    r["meta"][field] = "invalid"
    with pytest.raises(DataError):
        parse(data)


@pytest.mark.parametrize("case", ["empty", "missing", "length", "duplicate", "reverse", "future", "zero", "jump", "nan"])
def test_malformed(sample, case):
    data, r, close, adj = sample
    ts = r["timestamp"]
    if case == "empty":
        ts.clear()
    elif case == "missing":
        del r["indicators"]["adjclose"]
    elif case == "length":
        adj.pop()
    elif case == "duplicate":
        ts[1] = ts[0] + 1
    elif case == "reverse":
        ts.reverse()
    elif case == "future":
        ts[-1] += 86400
    else:
        adj[-1] = {"zero": 0, "jump": adj[-1] * 1.41, "nan": float("nan")}[case]
    with pytest.raises(DataError):
        parse(data)


def test_error_safe():
    with pytest.raises(DataError, match="^Yahoo Not Found$"):
        parse({"chart": {"result": None, "error": {"code": "Not Found", "description": "private"}}})


@pytest.mark.parametrize("tail", [None, 5555, 0])
def test_last_valid_duplicate(sample, tail):
    data, r, close, adj = sample
    r["timestamp"].append(r["timestamp"][-1] + 5)
    close.append(close[-1])
    adj.append(tail)
    adj[3] = None
    warn = Mock()
    rows = parse(data, warn)["rows"]
    warn.assert_called_once_with("macro_duplicate_bar", date=str(DAYS[-1]))
    assert len(rows) == len(DAYS) - 1 and rows[-1]["adjclose"] == (tail or adj[-2])
    assert rows[3]["date"] == str(DAYS[4])


def test_closure(sample):
    data, r, close, adj = sample
    i = DAYS.index(date(2026, 11, 27))
    r["timestamp"][i] -= 86400
    with pytest.raises(DataError, match="closure"):
        parse(data)
    close[i] = adj[i] = None
    assert len(parse(data)["rows"]) == len(DAYS) - 1


@pytest.mark.parametrize("num,den", [(2, 1), (3, 2), (5, 4), (1, 3)])
def test_splits(sample, num, den):
    data, r, close, adj = sample
    r["events"]["splits"] = {"a": {"date": r["timestamp"][-1], "numerator": num, "denominator": den}}
    parse(data)
    close[-1] = adj[-1] = close[-2] * den / num
    with pytest.raises(DataError, match="split_unadjusted"):
        parse(data)


def test_double_dividend_even_on_rally(sample):
    data, r, close, adj = sample
    r["events"]["dividends"] = {str(i): {"date": r["timestamp"][-1] + i, "amount": amount}
                                for i, amount in enumerate([10, 5])}
    with pytest.raises(DataError, match="dividend_unadjusted"):
        parse(data)
    for i in range(len(adj) - 1):
        adj[i] *= 1 - 15 / close[-2]
    parse(data)


@pytest.mark.parametrize("case", ["first", "missing", "partial"])
def test_unverifiable_event(sample, case):
    data, r, close, adj = sample
    i = 0 if case == "first" else -1
    r["events"]["dividends"] = {"a": {"date": r["timestamp"][i], "amount": 15}}
    if case == "missing":
        adj[-2] = None
    warn = Mock()
    parse(data, warn, NOW.replace(hour=10) if case == "partial" else NOW)
    warn.assert_any_call("macro_event_unverified", date=str(DAYS[i]))
