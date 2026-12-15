from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest

from flowdash.calendar import is_trading_day
from flowdash.compute import dual_channel, etf_series, fng_series, freshness, funding_series, stable_series
from flowdash.model import DAY, dates
from flowdash.sources import binance, funding
from flowdash.sources.defillama_stables import COLUMNS


def etf_fixture(synthetic):
    settings = synthetic("COMPUTE")["etf"]
    end = date.fromisoformat(settings["end"])
    amount = settings["daily_usd_m"]
    rows = [{"date": str(day), "status": "final", "total_usd_m": amount}
            for day in dates(end - 29 * DAY, end) if is_trading_day(day)]
    return settings, end, rows


def test_etf_30d_excludes_weekends_and_holidays(synthetic):
    settings, end, rows = etf_fixture(synthetic)
    result, = etf_series(rows, end, end)
    assert result["window_start"] == "2025-01-07"
    assert result["trading_days"] == 20
    assert result["rolling_30d_usd_b"] == pytest.approx(20 * settings["daily_usd_m"] / 1000)
    assert result["missing_dates"] == []
    closed = date(2025, 1, 9)
    assert etf_series(rows, closed, closed)[0]["status"] == "closed"


@pytest.mark.parametrize("state", ["missing", "pending", "partial"])
def test_etf_30d_null_for_any_incomplete_session(synthetic, state):
    settings, end, rows = etf_fixture(synthetic)
    absent = settings["missing_day"]
    rows = [row for row in rows if row["date"] != absent]
    if state != "missing":
        rows.append({"date": absent, "status": state, "total_usd_m": None})
    result, = etf_series(rows, end, end)
    assert result["rolling_30d_usd_b"] is None
    assert result["missing_dates"] == [absent]


def test_etf_missing_row_before_gate_is_pending_and_keeps_30d_null(synthetic):
    _, end, rows = etf_fixture(synthetic)
    rows = [row for row in rows if row["date"] != str(end)]
    cutoff = datetime(2025, 2, 6, 6, tzinfo=UTC)
    pending, = etf_series(rows, end, end, now=cutoff - timedelta(seconds=1))
    missing, = etf_series(rows, end, end, now=cutoff)
    assert pending["status"] == "pending" and missing["status"] == "missing"
    assert pending["daily_usd_m"] is None and pending["rolling_30d_usd_b"] is None
    assert missing["daily_usd_m"] is None and missing["rolling_30d_usd_b"] is None
    assert pending["missing_dates"] == [] and missing["missing_dates"] == [str(end)]


def test_fng_mean_30d_requires_contiguous_daily_values():
    # Synthetic test data.
    end = date(2026, 12, 11)
    rows = [{"date": str(day), "value": index, "status": "final", "classification": "Fear"}
            for index, day in enumerate(dates(end - 29 * DAY, end))]
    assert fng_series(rows, end, end)[0]["mean_30d"] == 14.5
    assert fng_series(rows[1:], end, end)[0]["mean_30d"] is None


def stable_fixture(synthetic):
    settings = synthetic("COMPUTE")["stablecoins"]
    start = date.fromisoformat(settings["start"])
    initial = settings["initial_usd"]
    daily = settings["daily_change_usd"]
    rows = [
        {"date": str(start + i * DAY), "status": "final",
         **{key: float(Decimal(str(amount)) + change * i)
            for key, amount, change in zip(COLUMNS, initial, daily)}}
        for i in range(32)
    ]
    return start, daily, rows


def test_stable_30d_delta_identity(synthetic):
    start, daily, rows = stable_fixture(synthetic)
    point, = stable_series(rows, start + 30 * DAY, start + 30 * DAY)
    delta = point["daily_usd_m"]
    rolling = point["rolling_30d_usd_b"]
    assert [delta[key] for key in ("total", "usdt", "usdc", "others")] == pytest.approx([300, 120, 135, 45])
    assert rolling["total"] == pytest.approx(daily[0] * 30 / 1e9)
    assert rolling["fiat"] == pytest.approx(sum(daily[1:]) * 30 / 1e9)
    assert abs((rolling["total"] - sum(rolling[key] for key in ("usdt", "usdc", "others"))) * 1e9) < 0.01
    assert point["window_start"] == str(start + DAY)
    assert point["baseline_date"] == str(start)


@pytest.mark.parametrize("kind", ["missing", "provisional"])
def test_stable_30d_cannot_cross_missing_or_unsettled_date(synthetic, kind):
    start, _, rows = stable_fixture(synthetic)
    missing = rows[3]["date"]
    if kind == "missing":
        del rows[3]
    else:
        rows[3]["status"] = "provisional"
    point, = stable_series(rows, start + 30 * DAY, start + 30 * DAY)
    assert point["rolling_30d_usd_b"]["total"] is None
    assert point["missing_30d_dates"]["total"] == [missing]
    assert point["daily_usd_m"]["total"] == 300


def test_stable_per_component_missing_and_layered_anomalies(synthetic):
    start, _, rows = stable_fixture(synthetic)
    rows[30]["usdc_circ_usd"] = None
    day = start + 30 * DAY
    point, = stable_series(rows, day, day)
    assert point["daily_usd_m"]["fiat"] is None
    assert point["daily_usd_m"]["usdt"] == 120
    assert point["rolling_30d_usd_b"]["total"] == 9.0

    rows[30]["usdc_circ_usd"] = rows[29]["usdc_circ_usd"] + 900_000_000
    rows[30]["total_circ_usd"] += 5_000_000_000
    point, = stable_series(rows, day, day)
    assert point["anomaly"] == ["total", "others", "usdc"]
    assert point["daily_usd_m"]["total"] == 5300


def test_funding_24h_and_annualization(synthetic):
    args = synthetic("COMPUTE")["funding"]
    day = date.fromisoformat(args["date"])
    base = binance.millis(datetime.fromisoformat(args["date"] + "T00:00:00Z"))
    hour = funding.HOUR_MS
    points = [(base - 8 * hour, "0"), (base - 1, args["rates"][0]),
              (base + 8 * hour + 2, args["rates"][1]), (base + 16 * hour + 3, args["rates"][2])]
    rows = funding.parse(points, "binance", Mock())
    point, tomorrow = funding_series(rows, day, day + DAY)
    assert point["daily_rate"] == pytest.approx(0.00028)
    assert point["apr"] == pytest.approx(0.00028 * 365)
    assert tomorrow["apr"] is None
    assert tomorrow["avg_apr_7d"] == point["apr"] and tomorrow["valid_days_7d"] == 1

    incomplete = funding.parse(points[:-1], "binance", Mock())
    assert funding_series(incomplete, day, day)[0]["apr"] is None
    incoherent = [{**row, "source": "bybit"} if index == 2 else row for index, row in enumerate(rows)]
    assert funding_series(incoherent, day, day)[0]["apr"] is None
    missing_midday = funding.parse([points[0], points[1], points[3]], "binance", Mock())
    assert funding_series(missing_midday, day, day)[0]["apr"] is None


@pytest.mark.parametrize("etf, fiat, state", [
    (1, 1, "inflow"), (-1, -1, "outflow"), (1, -1, "divergent"),
    (-0.5, 1, "neutral"), (1, 0.5, "neutral"), (1, None, "unavailable"),
])
def test_dual_channel_threshold_and_intervals(etf, fiat, state):
    left = {"rolling_30d_usd_b": etf, "date": "2026-12-10", "window_start": "2026-11-11", "trading_days": 20}
    right = {"rolling_30d_usd_b": {"fiat": fiat}, "date": "2026-12-11", "window_start": "2026-11-12",
             "baseline_date": "2026-11-11"}
    result = dual_channel(left, right)
    assert result["state"] == state
    assert result["etf"]["trading_days"] == 20 and result["etf"]["end"] != result["stablecoins"]["end"]


@pytest.mark.parametrize("source", ["stablecoins", "fng", "btc_price"])
def test_daily_freshness(source):
    now = datetime(2026, 12, 11, tzinfo=UTC)
    assert freshness(source, "2026-12-10", now) == "fresh"
    assert freshness(source, "2026-12-09", now) == "delayed"
    assert freshness(source, "2026-12-08", now) == "stale"
    assert freshness(source, "2026-12-10", now, failed=True) == "delayed"
    assert freshness(source, None, now) == "stale"


def test_funding_freshness():
    assert freshness("funding", "2026-12-10T16:00Z", datetime(2026, 12, 11, 4, tzinfo=UTC)) == "fresh"
    assert freshness("funding", "2026-12-10T16:00Z", datetime(2026, 12, 11, 4, 0, 1, tzinfo=UTC)) == "delayed"
    assert freshness("funding", "2026-12-10T16:00Z", datetime(2026, 12, 11, 16, tzinfo=UTC)) == "delayed"
    assert freshness("funding", "2026-12-10T16:00Z", datetime(2026, 12, 11, 16, 0, 1, tzinfo=UTC)) == "stale"


def test_etf_freshness_eastern_gate_and_nyse_holiday():
    now = datetime(2025, 1, 11, 5, 59, tzinfo=UTC)
    assert freshness("etf_flows", "2025-01-08", now) == "fresh"
    after = now + timedelta(minutes=1)
    assert freshness("etf_flows", "2025-01-10", after) == "fresh"
    assert freshness("etf_flows", "2025-01-08", after) == "delayed"
    assert freshness("etf_flows", "2025-01-07", after) == "stale"


def test_etf_legacy_partial_in_rolling_window(synthetic):
    settings, end, rows = etf_fixture(synthetic)
    rows[-2]["by_fund"] = {"ARKB": 0, "NEW": None}
    rows[-1].update(status="partial", total_usd_m=None, by_fund={"BTC": 0, "ARKB": None, "NEW": None})
    rows.append({"date": str(end + DAY), "status": "final", "total_usd_m": 1, "by_fund": {"NEW": 1}})
    point, = etf_series(rows, end, end)
    assert point["daily_usd_m"] is None and point["provisional_total_usd_m"] == 0
    assert point["missing_funds"] == ["ARKB"] and not point["missing_dates"]
    assert point["rolling_30d_includes_provisional"]
    assert point["rolling_30d_usd_b"] == pytest.approx(19 * settings["daily_usd_m"] / 1000)
    assert dual_channel(point, None)["etf"]["value_usd_b"] is None
