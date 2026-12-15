import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from flowdash.build import DASHBOARD_PATH, make_dashboard
from flowdash.calendar import is_trading_day
from flowdash.cli import main
from flowdash.http import HttpClient
from flowdash.lock import operation_lock
from flowdash.sources import binance, bybit, defillama_stables as stable, farside, fng
from flowdash.store import SERIES, read_rows
from flowdash.update import STATUS_PATH, _funding

NOW = datetime.fromisoformat("2026-12-11T16:56:42Z")


def http_session(recorded, failures=None):
    def serve(url, **kwargs):
        files = {
            farside.URL: "farside_all.html",
            **dict(zip(stable.URLS, ("defillama_all.json", "defillama_usdt.json", "defillama_usdc.json"))),
            fng.URL: "fng.json",
            binance.PRICE_URL: "binance_klines.json",
            binance.FUNDING_URL: "binance_funding.json",
            bybit.PRICE_URL: "bybit_kline.json",
            bybit.FUNDING_URL: "bybit_funding.json",
        }
        filename = files[url]
        response = Mock(status_code=(failures or {}).get(url, 200))
        if response.status_code == 200:
            if filename.endswith(".html"):
                response.text = recorded(filename)
            else:
                payload = recorded(filename)
                if url == binance.PRICE_URL:
                    payload = payload[-kwargs["params"]["limit"]:]
                elif url == bybit.PRICE_URL:
                    payload["result"]["list"] = payload["result"]["list"][:kwargs["params"]["limit"]]
                response.json.return_value = payload
        return response

    session = Mock()
    session.get.side_effect = serve
    return session


def run(root, session, command):
    return main(command, root=root, clock=lambda: NOW, client_factory=lambda: HttpClient(session, Mock()))


def test_update_fallback_on_451_and_byte_identical(tmp_path, recorded):
    session = http_session(recorded, {binance.PRICE_URL: 451, binance.FUNDING_URL: 451})
    assert run(tmp_path, session, ["update"]) == 0
    urls = [call.args[0] for call in session.get.call_args_list]
    for primary, backup in [(binance.PRICE_URL, bybit.PRICE_URL), (binance.FUNDING_URL, bybit.FUNDING_URL)]:
        index = urls.index(primary)
        assert urls[index + 1] == backup
        assert urls.count(primary) == 1
    targets = list((tmp_path / "data").glob("*.json"))
    original = [path.read_bytes() for path in targets]
    assert len(original) == len(SERIES)
    assert run(tmp_path, http_session(recorded, {binance.PRICE_URL: 451, binance.FUNDING_URL: 451}),
               ["update"]) == 0
    assert original == [path.read_bytes() for path in targets]
    assert {row["source"] for row in read_rows(tmp_path, "funding")} == {"bybit"}


@pytest.mark.parametrize("command, limit", [(["update"], 4), (["backfill", "--days", "2"], 2)])
def test_price_requests_only_needed_candles_from_both_providers(tmp_path, recorded, command, limit):
    session = http_session(recorded, {binance.PRICE_URL: 451})
    assert run(tmp_path, session, command) == 0
    price_requests = [(call.args[0], call.kwargs["params"]["limit"]) for call in session.get.call_args_list
                      if call.args[0] in (binance.PRICE_URL, bybit.PRICE_URL)]
    assert price_requests == [(binance.PRICE_URL, limit), (bybit.PRICE_URL, limit)]
    assert len(read_rows(tmp_path, "btc_price")) == limit


@pytest.mark.parametrize("seconds, first_day", [(0, 8), (1, 9)])
def test_funding_daily_retains_whole_utc_days_inside_72_hours(monkeypatch, seconds, first_day):
    # Synthetic test data.
    now = datetime(2026, 12, 11, tzinfo=UTC) + timedelta(seconds=seconds)
    points = [(binance.millis(datetime(2026, 12, day, hour, tzinfo=UTC)), "0.0001")
              for day in range(first_day - 1, 11) for hour in (0, 8, 16)]
    fetch = Mock(return_value=points)
    monkeypatch.setattr(binance, "fetch_funding", fetch)
    client, warn = Mock(), Mock()
    rows, observed = _funding(client, lambda: now, None, warn)
    fetch.assert_called_once_with(client, datetime(2026, 12, first_day - 1, tzinfo=UTC), now)
    assert rows[0]["funding_time_utc"] == f"2026-12-{first_day:02d}T00:00:00Z"
    assert rows[0]["interval_h"] == 8
    assert observed == now
    warn.assert_not_called()


def test_daily_funding_fallback_does_not_report_drift_for_today_minus_three(tmp_path, recorded):
    assert run(tmp_path, http_session(recorded), ["backfill", "--days", "5"]) == 0
    session = http_session(recorded, {binance.FUNDING_URL: 451})
    assert run(tmp_path, session, ["update"]) == 0
    rows = read_rows(tmp_path, "funding")
    assert {row["source"] for row in rows if row["funding_time_utc"].startswith("2026-12-08")} == {"binance"}
    assert {row["source"] for row in rows if row["funding_time_utc"].startswith("2026-12-09")} == {"bybit"}
    status = json.loads((tmp_path / STATUS_PATH).read_text())
    assert "historical_drift" not in {warning["code"] for warning in status["sources"]["funding"]["warnings"]}


def test_partial_http_failure_preserves_source_and_build_runs(tmp_path, recorded):
    assert run(tmp_path, http_session(recorded), ["backfill", "--days", "5"]) == 0
    old_rows = (tmp_path / "data/stablecoins.json").read_bytes()
    failed = http_session(recorded, {stable.URLS[1]: 404})
    assert run(tmp_path, failed, ["update"]) != 0
    assert (tmp_path / "data/stablecoins.json").read_bytes() == old_rows
    assert any(call.args[0] == binance.FUNDING_URL for call in failed.get.call_args_list)
    status = json.loads((tmp_path / STATUS_PATH).read_text())
    assert status["failed_sources"] == ["stablecoins"]
    assert status["sources"]["stablecoins"]["last_success_utc"] == "2026-12-11T16:56:42Z"

    no_http = Mock(side_effect=AssertionError("build should never instantiate HTTP"))
    assert main(["build"], root=tmp_path, clock=lambda: NOW, client_factory=no_http) == 0
    dashboard = json.loads((tmp_path / DASHBOARD_PATH).read_text())
    assert dashboard["errors"][0]["source"] == "stablecoins"
    assert dashboard["badges"]["stablecoins"]["state"] == "delayed"
    assert dashboard["kpis"]["fng"]["value"] == 5
    assert dashboard["kpis"]["etf_flows"]["daily_usd_m"] == -40.8


def test_update_failure_on_one_source_still_writes_the_rest(tmp_path, recorded):
    session = http_session(recorded, {farside.URL: 404})
    assert run(tmp_path, session, ["update"]) != 0
    assert not (tmp_path / "data/etf_flows.json").exists()
    assert len(list((tmp_path / "data").glob("*.json"))) == 4
    assert main(["build"], root=tmp_path, clock=lambda: NOW) == 0
    assert json.loads((tmp_path / DASHBOARD_PATH).read_text())["errors"][0]["source"] == "etf_flows"


def test_dashboard_json_contract_without_market_files(tmp_path):
    assert main(["build"], root=tmp_path, clock=lambda: NOW) == 0
    payload = (tmp_path / DASHBOARD_PATH).read_text()

    def reject(value):
        raise AssertionError(f"Non-JSON number: {value}")

    result = json.loads(payload, parse_constant=reject)
    assert result == make_dashboard(dict.fromkeys(SERIES, []), {}, NOW)
    assert set(result) == {"schema_version", "generated_utc", "last_updated_utc", "data_available",
                           "range", "series", "kpis", "badges", "sources", "errors", "notices", "methodology"}
    assert set(result["badges"]) == set(SERIES)
    assert all(set(badge) == {"label", "state", "latest_observation", "last_success_utc", "failed", "expected_date"}
               for badge in result["badges"].values())
    assert set(result["kpis"]) == set(SERIES) | {"dual_channel"}
    required = {
        "etf_flows": {"date", "status", "daily_usd_m", "rolling_30d_usd_b", "trading_days", "missing_dates"},
        "stablecoins": {"date", "status", "rolling_30d_usd_b", "circulation_usd_b", "daily_usd_m", "anomaly"},
        "fng": {"date", "status", "value", "classification", "mean_30d"},
        "btc_price": {"date", "status", "open", "close", "source"},
        "funding": {"date", "status", "source", "apr", "daily_rate", "avg_apr_7d"},
    }
    for name, rows in result["series"].items():
        assert len(rows) == 90
        assert all(required[name] <= row.keys() for row in rows)
        assert rows[0]["date"] == result["range"]["start"] and rows[-1]["date"] == result["range"]["end"]
    assert result["kpis"]["dual_channel"]["state"] == "unavailable"


def test_dashboard_marks_unreported_etf_days_pending_before_eastern_gate():
    now = datetime.fromisoformat("2026-12-11T02:00:00Z")
    result = make_dashboard(dict.fromkeys(SERIES, []), {}, now)
    missing, yesterday, today = result["series"]["etf_flows"][-3:]
    assert missing["date"] == "2026-12-09" and missing["status"] == "missing"
    for row, day in [(yesterday, "2026-12-10"), (today, "2026-12-11")]:
        assert row["date"] == day and row["status"] == "pending"
        assert row["daily_usd_m"] is None and row["rolling_30d_usd_b"] is None
        assert day not in row["missing_dates"]


def test_dashboard_marks_etf_calendar_unavailable_outside_known_years():
    now = datetime(2031, 1, 2, tzinfo=UTC)
    result = make_dashboard(dict.fromkeys(SERIES, []), {}, now)
    assert result["series"]["etf_flows"][-1]["status"] == "calendar_unavailable"
    assert result["notices"][0]["code"] == "calendar_unavailable"


def test_cli_rejects_overlapping_update_and_build(tmp_path):
    with operation_lock(tmp_path / "logs/flowdash.lock"):
        assert main(["update"], root=tmp_path, clock=lambda: NOW) != 0
        assert main(["build"], root=tmp_path, clock=lambda: NOW) != 0
    assert main(["build"], root=tmp_path, clock=lambda: NOW) == 0


def test_build_failure_preserves_dashboard_and_records_status(tmp_path, recorded):
    assert run(tmp_path, http_session(recorded), ["update"]) == 0
    assert main(["build"], root=tmp_path, clock=lambda: NOW) == 0
    dashboard = tmp_path / DASHBOARD_PATH
    original = dashboard.read_bytes()
    series = tmp_path / "data/fng.json"
    observation = series.read_bytes()
    series.write_text('{"rows": NaN}')
    assert main(["build"], root=tmp_path, clock=lambda: NOW) != 0
    assert dashboard.read_bytes() == original
    assert json.loads((tmp_path / STATUS_PATH).read_text())["build_error"]["message"]
    series.write_bytes(observation)
    assert main(["build"], root=tmp_path, clock=lambda: NOW) == 0
    assert json.loads((tmp_path / STATUS_PATH).read_text())["build_error"] is None


def test_dashboard_partial_etf_keeps_last_final_channel(recorded):
    data = {name: [] for name in SERIES}
    files = ("defillama_all.json", "defillama_usdt.json", "defillama_usdc.json")
    data["stablecoins"] = stable.parse([recorded(name) for name in files], NOW)
    # Synthetic ETF history with a full rolling window.
    for offset in range(35, 0, -1):
        day = NOW.date() - timedelta(days=offset)
        if is_trading_day(day):
            data["etf_flows"].append({"date": str(day), "status": "final",
                                      "by_fund": {"ARKB": 40}, "total_usd_m": 40})
    before = make_dashboard(data, {}, NOW)["kpis"]["dual_channel"]
    assert before["state"] != "unavailable"
    data["etf_flows"].append({"date": "2026-12-11", "status": "partial", "total_usd_m": None,
                              "by_fund": {"ARKB": None, "BTC": 123}})
    result = make_dashboard(data, {}, NOW)
    point = result["kpis"]["etf_flows"]
    assert point["date"] == "2026-12-11" and point["daily_usd_m"] is None
    assert point["provisional_total_usd_m"] == 123 and point["missing_funds"] == ["ARKB"]
    assert point["rolling_30d_includes_provisional"]
    assert result["kpis"]["dual_channel"] == before
    assert before["etf"]["end"] == result["badges"]["etf_flows"]["latest_observation"] == "2026-12-10"
