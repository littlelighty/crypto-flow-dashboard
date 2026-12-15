from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest

from flowdash.model import DataError
from flowdash.sources import binance, bybit
from flowdash.store import read_rows, upsert
from flowdash.validate import limited_coverage

NOW = datetime(2026, 12, 11, 17, tzinfo=UTC)


def stable_row(day, total=280e9, usdt=172e9, usdc=69e9, status="final", fetched="2026-12-11T17:00:00Z"):
    # Synthetic test data.
    return {"date": day, "total_circ_usd": total, "usdt_circ_usd": usdt, "usdc_circ_usd": usdc,
            "status": status, "fetched_utc": fetched}


def etf_row(day, total, status="final", fetched="2026-12-11T17:00:00Z"):
    # Synthetic test data.
    return {"date": day, "total_usd_m": total, "status": status, "by_fund": {"IBIT": total},
            "sum_check_diff": 0, "fetched_utc": fetched}


def test_idempotent_sorted_and_preserves_observation_timestamp(tmp_path):
    warn = Mock()
    first = [stable_row("2026-12-09"), stable_row("2026-12-08")]
    upsert(tmp_path, "stablecoins", first, NOW, warn)
    target = tmp_path / "data/stablecoins.json"
    initial = target.read_bytes()
    second = [{**row, "fetched_utc": "2026-12-11T19:00:00Z"} for row in reversed(first)]
    upsert(tmp_path, "stablecoins", second, NOW + timedelta(hours=2), warn)
    assert target.read_bytes() == initial
    assert [row["date"] for row in read_rows(tmp_path, "stablecoins")] == ["2026-12-08", "2026-12-09"]
    warn.assert_not_called()


def test_etf_upsert_window_final_drift_and_pending_promotion(tmp_path):
    warn = Mock()
    original = [etf_row(f"2026-11-{day:02d}", 100) for day in range(1, 13)]
    original[-1] = etf_row("2026-11-12", None, "partial")
    upsert(tmp_path, "etf_flows", original, NOW, warn)
    new = list(original)
    new[0] = etf_row("2026-11-01", 200)
    new[-3] = etf_row("2026-11-10", 100.05)
    new[-2] = etf_row("2026-11-11", 110)
    new[-1] = etf_row("2026-11-12", 120)
    rows = upsert(tmp_path, "etf_flows", new, NOW, warn)
    assert [rows[i]["total_usd_m"] for i in (0, -3, -2, -1)] == [100, 100, 110, 120]
    assert [call.args[0] for call in warn.call_args_list] == ["historical_drift", "final_revision"]
    downgraded = list(new)
    downgraded[-1] = etf_row("2026-11-12", None, "pending")
    assert upsert(tmp_path, "etf_flows", downgraded, NOW, Mock())[-1]["status"] == "final"


def test_provisional_price_and_final_tolerance(tmp_path):
    warn = Mock()
    base = {"date": "2026-12-10", "open": 50_000, "close": 50_100, "source": "binance",
            "status": "provisional"}
    upsert(tmp_path, "btc_price", [base], NOW, warn)
    after = {**base, "close": 50_120, "status": "final"}
    assert upsert(tmp_path, "btc_price", [after], NOW, warn) == [after]
    assert upsert(tmp_path, "btc_price", [{**after, "open": 50_005}], NOW, warn) == [after]
    warn.assert_not_called()


def test_price_can_update_and_finalize_outside_overwrite_window(tmp_path):
    # Synthetic test data.
    warn = Mock()
    provisional = {"date": "2026-12-07", "open": 50_000, "close": 50_100,
                   "source": "binance", "status": "provisional"}
    upsert(tmp_path, "btc_price", [provisional], NOW - timedelta(days=4), warn)
    revised = {**provisional, "close": 50_110}
    assert upsert(tmp_path, "btc_price", [revised], NOW, warn) == [revised]
    final = {**revised, "status": "final"}
    assert upsert(tmp_path, "btc_price", [final], NOW, warn) == [final]
    assert upsert(tmp_path, "btc_price", [provisional], NOW, warn) == [final]
    warn.assert_not_called()


@pytest.mark.parametrize("status", ["pending", "partial"])
def test_etf_can_finalize_outside_overwrite_window(tmp_path, status):
    warn = Mock()
    sessions = ["02", "03", "04", "05", "06", "09", "10", "11", "12", "13", "16"]
    old = [etf_row("2026-11-02", None, status)] + [etf_row(f"2026-11-{day}", 100) for day in sessions[1:]]
    upsert(tmp_path, "etf_flows", old, NOW, warn)
    final = [etf_row("2026-11-02", 50), *old[1:]]
    assert upsert(tmp_path, "etf_flows", final, NOW, warn) == final
    assert upsert(tmp_path, "etf_flows", old, NOW, warn) == final
    warn.assert_not_called()


def test_price_backup_preserves_binance_final_and_fills_new_and_provisional_days(tmp_path):
    # Synthetic test data.
    warn = Mock()
    base = {"open": 50_000, "close": 50_100, "source": "binance", "status": "final"}
    old = [{**base, "date": "2026-12-07"}, {**base, "date": "2026-12-09"},
           {**base, "date": "2026-12-10", "status": "provisional"}]
    upsert(tmp_path, "btc_price", old, NOW, warn)
    fallback = [{**row, "close": 51_000, "source": "bybit", "status": "final"} for row in old]
    fallback.append({**fallback[-1], "date": "2026-12-11", "status": "provisional"})
    assert upsert(tmp_path, "btc_price", fallback, NOW, warn) == [*old[:2], *fallback[2:]]
    warn.assert_not_called()
    primary = {**base, "date": "2026-12-10"}
    assert upsert(tmp_path, "btc_price", [primary], NOW, warn)[2] == primary
    assert warn.call_args.args == ("final_revision",)


def test_stable_regime_change_backups_and_full_replace(tmp_path):
    warn = Mock()
    original = [stable_row(f"2026-12-{number:02d}") for number in range(1, 11)]
    upsert(tmp_path, "stablecoins", original, NOW, warn)
    target = tmp_path / "data/stablecoins.json"
    old_bytes = target.read_bytes()
    after = [{**row, "total_circ_usd": row["total_circ_usd"] + 2e9,
              "fetched_utc": "2026-12-11T18:00:00Z"} for row in original]
    upsert(tmp_path, "stablecoins", after, NOW, warn)
    backup = tmp_path / "data/snapshots/2026-12-11/stablecoins.json"
    assert backup.read_bytes() == old_bytes
    assert read_rows(tmp_path, "stablecoins") == after
    assert warn.call_args.args == ("methodology_shift",)
    assert warn.call_args.kwargs["dates"] == 10
    assert warn.call_args.kwargs["max_abs_delta_usd"]["total_circ_usd"] == 2e9
    write_once = target.read_bytes()
    warn.reset_mock()
    upsert(tmp_path, "stablecoins", after, NOW, warn)
    assert target.read_bytes() == write_once
    assert list(backup.parent.iterdir()) == [backup]
    warn.assert_not_called()


def test_multiple_stable_regime_changes_preserve_each_backup(tmp_path):
    warn = Mock()
    target = tmp_path / "data/stablecoins.json"
    versions = []
    for total in (280e9, 282e9, 284e9):
        upsert(tmp_path, "stablecoins", [stable_row("2026-12-10", total=total)], NOW, warn)
        versions.append(target.read_bytes())
    first, second = [tmp_path / call.kwargs["snapshot"] for call in warn.call_args_list]
    assert first.name == "stablecoins.json"
    assert second.match("stablecoins-*.json")
    assert [first.read_bytes(), second.read_bytes()] == versions[:2]


@pytest.mark.parametrize("change, error", [
    ("omit", "requires every stored date"), ("downgrade", "would replace a final observation"),
])
def test_stable_regime_change_rejects_incomplete_replacement(tmp_path, change, error):
    warn = Mock()
    old = [stable_row("2026-12-09"),
           stable_row("2026-12-10", status="provisional" if change == "omit" else "final")]
    upsert(tmp_path, "stablecoins", old, NOW, warn)
    changed_day = "2026-12-11" if change == "omit" else "2026-12-10"
    new = [stable_row("2026-12-09", total=282e9), stable_row(changed_day, status="provisional")]
    with pytest.raises(DataError, match=error):
        upsert(tmp_path, "stablecoins", new, NOW, warn)
    assert read_rows(tmp_path, "stablecoins") == old
    assert not (tmp_path / "data/snapshots").exists()
    warn.assert_not_called()


def test_stable_rejects_negative_others_without_write(tmp_path):
    warn = Mock()
    rows = [stable_row("2026-12-10")]
    upsert(tmp_path, "stablecoins", rows, NOW, warn)
    target = tmp_path / "data/stablecoins.json"
    old_bytes = target.read_bytes()
    with pytest.raises(DataError, match="Others < 0"):
        upsert(tmp_path, "stablecoins", [stable_row("2026-12-10", usdt=250e9)], NOW, warn)
    assert target.read_bytes() == old_bytes
    assert not (tmp_path / "data/snapshots").exists()


def test_stable_provisional_replacement_under_same_regime(tmp_path):
    warn = Mock()
    rows = [stable_row("2026-12-10", status="provisional")]
    upsert(tmp_path, "stablecoins", rows, NOW, warn)
    after = [stable_row("2026-12-10", total=290e9)]
    assert upsert(tmp_path, "stablecoins", after, NOW, warn) == after
    warn.assert_not_called()


def test_full_history_coverage_rejects_missing_final_dates(tmp_path):
    warn = Mock()
    before = [etf_row("2026-12-08", 2), etf_row("2026-12-09", 10)]
    upsert(tmp_path, "etf_flows", before, NOW, warn)
    with pytest.raises(DataError, match="missing final date 2026-12-09"):
        upsert(tmp_path, "etf_flows", [before[0], etf_row("2026-12-10", 13)], NOW, warn)
    assert read_rows(tmp_path, "etf_flows") == before


@pytest.mark.parametrize("compensate, error", [
    (False, "lost coverage for usdc_circ_usd"), (True, "lost a stablecoin value on 2026-12-10"),
])
def test_stable_coverage_rejects_erased_final_values(tmp_path, compensate, error):
    old = [stable_row("2026-12-09", usdc=None), stable_row("2026-12-10")]
    upsert(tmp_path, "stablecoins", old, NOW, Mock())
    new = [stable_row("2026-12-09", usdc=69e9 if compensate else None), stable_row("2026-12-10", usdc=None)]
    with pytest.raises(DataError, match=error):
        upsert(tmp_path, "stablecoins", new, NOW, Mock())
    assert read_rows(tmp_path, "stablecoins") == old


def test_fng_final_revisions_obey_two_day_window(tmp_path):
    # Synthetic test data.
    warn = Mock()
    old = [{"date": f"2026-12-{day:02d}", "value": 50, "classification": "Neutral", "status": "final"}
           for day in (9, 10, 11)]
    upsert(tmp_path, "fng", old, NOW, warn)
    new = [{**row, "value": 49} for row in old]
    assert upsert(tmp_path, "fng", new, NOW, warn) == [old[0], *new[1:]]
    assert [(call.args[0], call.kwargs["date"]) for call in warn.call_args_list] == [
        ("historical_drift", "2026-12-09"), ("final_revision", "2026-12-10"), ("final_revision", "2026-12-11"),
    ]


def test_limited_coverage_checks_interior_date():
    with pytest.raises(DataError, match="2026-12-09"):
        limited_coverage([{"date": "2026-12-08"}, {"date": "2026-12-10"}, {"date": "2026-12-11"}],
                         date(2026, 12, 11), 3)


def settlement_rows(day, source, hours=(0, 8, 16)):
    # Synthetic test data.
    return [{"funding_time_utc": f"{day}T{hour:02d}:00:00Z", "source": source, "rate": 0.0001,
             "interval_h": 8} for hour in hours]


def test_funding_change_provider_only_on_complete_day(tmp_path):
    warn = Mock()
    before = settlement_rows("2026-12-10", "binance")
    upsert(tmp_path, "funding", before, NOW, warn)
    partial = settlement_rows("2026-12-10", "bybit", (0, 8))
    assert upsert(tmp_path, "funding", partial, NOW, warn) == before
    warn.assert_not_called()
    after = settlement_rows("2026-12-10", "bybit")
    assert upsert(tmp_path, "funding", after, NOW, warn) == after
    assert warn.call_args.args == ("final_revision",)


def test_binance_funding_pages_advance_using_last_start_time():
    # Synthetic test data.
    now = datetime(2026, 12, 11, 16, tzinfo=UTC)
    end = binance.millis(now)
    start = now - timedelta(hours=500)
    first = binance.millis(start)
    hour = 3_600_000
    payload = [{"symbol": "BTCUSDT", "fundingTime": first + i * hour,
                "fundingRate": "0.0001"} for i in range(501)]
    client = Mock()
    client.json.side_effect = [payload[:500], payload[500:]]
    values = list(binance.fetch_funding(client, start, now))
    assert len(values) == 501 and values[-1][0] == end
    params = client.json.call_args.args[1]
    assert params["startTime"] == end - hour + 1
    client.sleep.assert_called_once_with(0.5)


@pytest.mark.parametrize("cursor", [None, "next"])
def test_bybit_funding_pages_use_cursor_or_endtime(cursor):
    # Synthetic test data.
    now = datetime(2026, 12, 11, 16, tzinfo=UTC)
    end = binance.millis(now)
    start = now - timedelta(hours=200)
    hour = 3_600_000
    observations = [{"symbol": "BTCUSDT", "fundingRateTimestamp": str(end - i * hour),
                     "fundingRate": "0.0001"} for i in range(201)]
    first = {"category": "linear", "list": observations[:200]}
    if cursor:
        first["nextPageCursor"] = cursor
    client = Mock()
    client.json.side_effect = [
        {"retCode": 0, "result": first},
        {"retCode": 0, "result": {"category": "linear", "list": observations[200:]}},
    ]
    values = list(bybit.fetch_funding(client, start, now))
    assert len(values) == 201
    params = client.json.call_args.args[1]
    if cursor:
        assert params["cursor"] == "next"
    else:
        assert params["endTime"] == end - 199 * hour - 1
    client.sleep.assert_called_once_with(0.5)


def test_failed_serialization_preserves_previous_json(tmp_path):
    from flowdash.store import write_json

    target = tmp_path / "series.json"
    write_json(target, {"value": 1})
    original = target.read_bytes()
    with pytest.raises(ValueError, match="JSON compliant"):
        write_json(target, {"value": float("nan")})
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]


def test_funding_same_provider_uses_exact_72_hour_window(tmp_path):
    now = datetime(2026, 12, 11, 8, tzinfo=UTC)
    before = settlement_rows("2026-12-08", "binance")
    after = [{**row, "rate": 0.0002} for row in before]
    upsert(tmp_path, "funding", before, now, Mock())
    warn = Mock()
    merged = upsert(tmp_path, "funding", after, now, warn)
    assert merged == [before[0], *after[1:]]
    assert [call.args[0] for call in warn.call_args_list] == ["final_revision", "historical_drift"]


def test_funding_provider_change_preserves_preexisting_times(tmp_path):
    before = settlement_rows("2026-12-10", "binance")
    after = settlement_rows("2026-12-10", "bybit", (1, 9, 17))
    upsert(tmp_path, "funding", before, NOW, Mock())
    warn = Mock()
    assert upsert(tmp_path, "funding", after, NOW, warn) == before
    assert warn.call_args.args == ("funding_switch_blocked",)


def test_funding_provider_change_outside_overwrite_window_is_silent(tmp_path):
    before = settlement_rows("2026-12-08", "binance")
    after = settlement_rows("2026-12-08", "bybit")
    warn = Mock()
    upsert(tmp_path, "funding", before, NOW, warn)
    assert upsert(tmp_path, "funding", after, NOW, warn) == before
    warn.assert_not_called()


def test_funding_merge_does_not_keep_legacy_unsupported_interval(tmp_path):
    before = settlement_rows("2026-12-10", "binance", (0, 16))
    before[1]["interval_h"] = 16
    upsert(tmp_path, "funding", before, NOW, Mock())
    after = [{**row, "interval_h": None} for row in before]
    assert upsert(tmp_path, "funding", after, NOW, Mock()) == [before[0], after[1]]


def test_partial_etf_upgrade_without_revision(tmp_path):
    from flowdash.sources import farside

    # Synthetic test data, after the ET cutoff.
    html = """<table class="etf"><tr><th>Date</th><th>IBIT</th><th>ARKB</th>
    <th>BTC</th><th>FBTC</th><th>Total</th></tr>
    <tr><td>09 Dec 2026</td><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td></tr>
    <tr><td>10 Dec 2026</td><td>(1.2)</td><td>-</td><td>0.5</td><td>-</td><td>(0.7)</td></tr></table>"""
    warn = Mock()
    partial = farside.parse(html, NOW, warn)
    assert partial[-1]["total_usd_m"] is None
    assert partial[-1]["provisional_total_usd_m"] == -0.7
    assert partial[-1]["missing_funds"] == ["ARKB", "FBTC"]
    upsert(tmp_path, "etf_flows", partial, NOW, warn)
    progress = farside.parse(html.replace(">-<", ">0<", 1), NOW, warn)
    assert progress[-1]["missing_funds"] == ["FBTC"]
    assert upsert(tmp_path, "etf_flows", progress, NOW, warn) == progress
    later = NOW + timedelta(hours=1)
    repeat = farside.parse(html.replace(">-<", ">0<", 1), later, warn)
    assert upsert(tmp_path, "etf_flows", repeat, later, warn) == progress
    final = farside.parse(html.replace(">-<", ">0<"), NOW, warn)
    assert final[-1]["total_usd_m"] == -0.7
    assert upsert(tmp_path, "etf_flows", final, NOW, warn) == final
    warn.assert_not_called()
