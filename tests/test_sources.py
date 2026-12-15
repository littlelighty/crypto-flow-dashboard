import csv
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from unittest.mock import Mock

import pytest
import requests

from flowdash.calendar import is_trading_day
from flowdash.compute import funding_series
from flowdash.http import HttpClient, USER_AGENT
from flowdash.model import DataError, dates
from flowdash.sources import binance, bybit, defillama_stables as stable, farside, fng, funding
from flowdash.validate import complete_funding_day

RECORDED_AT = datetime(2026, 12, 11, 16, 56, 42, tzinfo=UTC)


def test_farside_recorded(recorded):
    warn = Mock()
    rows = {row["date"]: row for row in farside.parse(recorded("farside_all.html"), RECORDED_AT, warn)}
    assert rows["2026-12-10"]["total_usd_m"] == -40.8
    assert rows["2026-12-10"]["by_fund"]["MSBT"] == -7.7
    assert rows["2026-12-09"]["total_usd_m"] == 177.1
    assert rows["2026-12-11"]["status"] == "pending"
    assert rows["2026-12-11"]["total_usd_m"] is None
    assert "2024-01-15" not in rows
    assert any(call.args == ("closure_placeholder",) for call in warn.call_args_list)


def test_farside_calendar_crosscheck(recorded):
    raw = list(csv.DictReader(StringIO(recorded("farside_dates.csv"))))
    trading, placeholders = set(), set()
    for row in raw:
        day = datetime.strptime(row["date_label"], "%d %b %Y").date()
        if is_trading_day(day):
            trading.add(day)
        else:
            assert row["all_funds_dash"] == "true" and row["total"] == "0.0"
            placeholders.add(day)
    assert len(raw) == len(trading) + len(placeholders) == 749
    assert len(placeholders) == 16
    assert date(2025, 1, 9) in placeholders
    assert trading == {day for day in dates(min(trading), max(trading)) if is_trading_day(day)}


def farside_html(headers, rows):
    header = "<tr>" + "".join(f"<th>{value}</th>" for value in headers) + "</tr>"
    body = "".join("<tr>" + "".join(f"<td>{value}</td>" for value in row) + "</tr>" for row in rows)
    return f'<table class="etf">{header}{body}</table>'


@pytest.mark.parametrize("label, cutoff", [("06 Mar 2026", "2026-03-07T06:00Z"),
                                           ("09 Mar 2026", "2026-03-10T05:00Z")])
def test_farside_dst_gate(synthetic, label, cutoff):
    fixture = synthetic("FARSIDE")
    selected = [r for r in fixture["rows"] if r[2] == label]
    # Test the clock with all funds reported.
    selected[0] = ["0" if value == "-" else value for value in selected[0]]
    html = farside_html(fixture["headers"], selected)
    cutoff = datetime.fromisoformat(cutoff)
    before, = farside.parse(html, cutoff - timedelta(seconds=1), Mock())
    after, = farside.parse(html, cutoff, Mock())
    assert before["status"] == "partial" and before["total_usd_m"] is None
    assert before["missing_funds"] == []
    assert after["status"] == "final"


def test_farside_reordered_sanity_and_unknown_rows(synthetic):
    fixture = synthetic("FARSIDE")
    html = farside_html(fixture["headers"], fixture["rows"])
    warn = Mock()
    first, second, third = farside.parse(html, datetime(2026, 3, 11, 10, tzinfo=UTC), warn)
    assert first["by_fund"]["MSBT"] == -1234.5 and first["by_fund"]["IBIT"] is None
    assert second["total_usd_m"] == 99
    assert third["status"] == "pending"
    assert [call.args[0] for call in warn.call_args_list] == ["sum_check_failed", "unknown_row"]


@pytest.mark.parametrize("total, expected_warning", [("0.1", True), ("(5.0)", True), ("0.0", False), ("-", False)])
def test_farside_all_dashes_warns_for_any_nonzero_total(total, expected_warning):
    # Synthetic test data.
    rows = [["11 Dec 2026", "-", "-", total]]
    warn = Mock()
    row, = farside.parse(farside_html(["Date", "IBIT", "FBTC", "Total"], rows), RECORDED_AT, warn)
    assert row["status"] == "pending" and row["total_usd_m"] is None
    if expected_warning:
        assert warn.call_args.args == ("sum_check_failed",)
        assert warn.call_args.kwargs["date"] == row["date"]
        assert warn.call_args.kwargs["total_usd_m"] != 0
    else:
        warn.assert_not_called()


def test_farside_rejects_nonzero_total_on_market_closure():
    # Synthetic test data for a Sunday.
    html = farside_html(["Date", "IBIT", "Total"], [["06 Dec 2026", "-", "1.0"]])
    with pytest.raises(DataError, match="NYSE closure"):
        farside.parse(html, RECORDED_AT, Mock())


def test_stable_recorded(recorded):
    payloads = [recorded(f"defillama_{name}.json") for name in ("all", "usdt", "usdc")]
    rows = stable.parse(payloads, RECORDED_AT)
    assert len(rows) == 35
    assert rows[-1]["status"] == "provisional"
    assert rows[-2]["status"] == "final"
    assert rows[-1]["total_circ_usd"] == pytest.approx(280.56e9, rel=1e-4)
    assert rows[-1]["usdt_circ_usd"] == pytest.approx(172.19e9, rel=1e-4)
    assert rows[-1]["usdc_circ_usd"] == pytest.approx(69.60e9, rel=1e-4)


def test_fng_recorded(recorded):
    latest = fng.parse(recorded("fng.json"), RECORDED_AT)[0]
    assert latest["value"] == 5
    assert latest["classification"] == "Extreme Fear"
    assert latest["date"] == "2026-12-11"
    assert latest["status"] == "final"


@pytest.mark.parametrize("source, expected", [("binance", 46921.02), ("bybit", 46903.7)])
def test_klines_recorded(recorded, source, expected):
    if source == "bybit":
        payload = bybit.result(recorded("bybit_kline.json"))["list"]
    else:
        payload = recorded("binance_klines.json")
    parsed = sorted((binance.parse_kline(row, RECORDED_AT, source) for row in payload), key=lambda row: row["date"])
    assert parsed[-1]["date"] == "2026-12-11"
    assert parsed[-1]["source"] == source and parsed[-1]["open"] == expected
    assert [row["status"] for row in parsed[-2:]] == ["final", "provisional"]


@pytest.mark.parametrize("provider, limit, end_key", [(binance, 1000, "endTime"), (bybit, 200, "end")])
def test_klines_fetch_uses_earliest_candle_to_page_backward(provider, limit, end_key):
    # Synthetic test data. Only timestamps are used during pagination.
    older = [[1]]
    newest = [[index] for index in range(2, limit + 2)]
    client = Mock()
    if provider is bybit:
        client.json.side_effect = [{"retCode": 0, "result": {"category": "linear", "list": page}}
                                   for page in (newest, older)]
    else:
        client.json.side_effect = [newest, older]
    assert provider.fetch_klines(client, limit + 1) == [[index] for index in range(2, limit + 2)] + older
    first, second = [call.args[1] for call in client.json.call_args_list]
    assert first["limit"] == limit and end_key not in first
    assert second[end_key] == 1
    client.sleep.assert_called_once_with(0.5)


@pytest.mark.parametrize("source", ["binance", "bybit"])
def test_funding_recorded(recorded, source):
    payload = recorded(f"{source}_funding.json")
    points = binance.funding_points(payload) if source == "binance" else bybit.funding_points(bybit.result(payload)["list"])
    rows = funding.parse(points, source, Mock())
    assert len(rows) == 15
    assert all(row["interval_h"] == 8 for row in rows[1:])
    assert rows[-1]["funding_time_utc"] == "2026-12-11T16:00:00Z"


def test_funding_timestamp_tolerance():
    base = binance.millis(datetime(2026, 12, 10, tzinfo=UTC))
    hour = funding.HOUR_MS
    warn = Mock()
    rows = funding.parse([(base - 1, "0.01"), (base + 8 * hour + 60_000, "0.02"),
                          (base + 16 * hour + 60_001, "0.03")], "binance", warn)
    assert [row["funding_time_utc"] for row in rows] == ["2026-12-10T00:00:00Z", "2026-12-10T08:00:00Z"]
    assert rows[1]["interval_h"] == 8
    assert warn.call_args.args == ("funding_timestamp_anomaly",)


def test_funding_rejects_consecutive_16_hour_gaps():
    # Synthetic test data with two missing settlements.
    day = date(2026, 12, 9)
    base = binance.millis(datetime(2026, 12, 9, tzinfo=UTC))
    points = [(base + offset * funding.HOUR_MS, "0.0001") for offset in (-8, 0, 16, 32, 40)]
    warn = Mock()
    rows = funding.parse(points, "binance", warn)
    assert [row["interval_h"] for row in rows] == [None, 8, None, None, 8]
    assert [call.args for call in warn.call_args_list] == [("funding_interval_anomaly",)] * 2
    assert funding_series(rows, day, day)[0]["daily_rate"] is None
    # Rows written by the old parser also cannot count as a complete day.
    assert not complete_funding_day([rows[1], {**rows[2], "interval_h": 16}])


def test_funding_accepts_latest_8_hour_gap_after_4_hour_schedule():
    # Synthetic test data with the last settlement switching to 8 hours.
    base = binance.millis(datetime(2026, 12, 9, tzinfo=UTC))
    points = [(base + offset * funding.HOUR_MS, "0.0001") for offset in (0, 4, 8, 16)]
    warn = Mock()
    rows = funding.parse(points, "binance", warn)
    assert [row["interval_h"] for row in rows] == [None, 4, 4, 8]
    warn.assert_not_called()


@pytest.mark.parametrize("code", [451, 403, 404])
def test_http_fast_fail(code):
    session = Mock()
    session.get.return_value.status_code = code
    sleep = Mock()
    with pytest.raises(DataError, match=f"HTTP {code}"):
        HttpClient(session, sleep).get(farside.URL)
    assert session.get.call_count == 1
    sleep.assert_not_called()


def test_http_retry_transport_and_status():
    session, sleep = Mock(), Mock()
    session.get.side_effect = [requests.Timeout(), Mock(status_code=429), Mock(status_code=500), Mock(status_code=200)]
    client = HttpClient(session, sleep)
    assert client.get(farside.URL).status_code == 200
    assert [call.args[0] for call in sleep.call_args_list] == [2, 4, 8]
    assert session.cookies.clear.call_count == 4
    assert session.get.call_args.kwargs == {
        "params": None, "timeout": 20, "allow_redirects": False, "headers": {"User-Agent": USER_AGENT},
    }


def test_http_retries_408_and_reports_exhaustion():
    session, sleep = Mock(), Mock()
    session.get.return_value.status_code = 408
    with pytest.raises(DataError, match="HTTP 408"):
        HttpClient(session, sleep).get(farside.URL)
    assert session.get.call_count == 4
    assert [call.args[0] for call in sleep.call_args_list] == [2, 4, 8]


def test_http_certificate_error_fails_without_retry():
    session, sleep = Mock(), Mock()
    session.get.side_effect = requests.exceptions.SSLError()
    with pytest.raises(DataError, match="certificate verification failed"):
        HttpClient(session, sleep).get(farside.URL)
    session.get.assert_called_once()
    sleep.assert_not_called()


def test_http_invalid_json_raises_data_error():
    session = Mock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.side_effect = requests.exceptions.JSONDecodeError("Malformed", "!", 0)
    with pytest.raises(DataError, match="Invalid JSON response"):
        HttpClient(session, Mock()).json(fng.URL)


def test_farside_sum_tolerance_scales_with_reporting_funds():
    # Synthetic test data.
    headers = ["Date", "A", "B", "C", "D", "E", "F", "Total"]
    entries = [
        ["09 Dec 2026", "1", "1", "1", "1", "1", "1", "6.35"],
        ["10 Dec 2026", "1", "1", "1", "1", "1", "1", "6.36"],
    ]
    warn = Mock()
    first, second = farside.parse(farside_html(headers, entries), RECORDED_AT, warn)
    assert first["sum_check_diff"] == 0.35
    assert second["total_usd_m"] == 6.36
    assert warn.call_count == 1 and warn.call_args.args == ("sum_check_failed",)


def test_farside_fund_lifecycle_and_settlement():
    # Synthetic data, newest first on the source page.
    headers = ["Date", "A", "B", "OLD", "NEW", "FUTURE", "Total"]
    rows = [
        ["07 Dec 2026", 1, 2, 0, "-", "-", 3],
        ["08 Dec 2026", 1, "-", "-", "-", "-", 1],
        ["09 Dec 2026", 1, 0, "-", 2, "-", 3],
        ["10 Dec 2026", 1, "-", "-", "-", "-", 1],
        ["11 Dec 2026", "-", "-", "-", "-", "-", "-"],
    ]

    def parse(now=RECORDED_AT):
        return farside.parse(farside_html(headers, reversed(rows)), now, Mock())

    pending, latest, launch, gap, first = parse()
    assert pending["status"] == "pending"
    assert [r["total_usd_m"] for r in (first, gap, launch)] == [3, 1, 3]
    assert latest["missing_funds"] == ["B", "NEW"]
    assert parse(datetime(2026, 12, 12, 6, tzinfo=UTC))[1]["total_usd_m"] == 1
    rows[3][2] = 0
    assert parse()[1]["missing_funds"] == ["NEW"]
    assert parse() == parse()
    rows[3][4] = 0
    assert parse()[1]["status"] == "final"
    for invalid in ("-", 100):
        rows[1][-1] = invalid
        assert parse()[3]["status"] == "partial"
