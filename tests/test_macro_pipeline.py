import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest

from flowdash import cli, macro_build, macro_store, macro_update
from flowdash.build import DASHBOARD_PATH
from flowdash.macro_build import MACRO_SITE_PATH, make_macro
from flowdash.macro_config import TICKERS
from flowdash.macro_store import MACRO_PATH, read_macro
from flowdash.model import ET, DataError
from flowdash.update import STATUS_PATH
from macro_fixture import DAYS, NOW, chart
from test_pipeline import http_session, run


def client():
    mock = Mock()
    mock.json.side_effect = lambda url, params: chart(url.split("/")[-1])
    return mock


def status(root):
    return json.loads((root / STATUS_PATH).read_text())


def update(root, http, **kwargs):
    return macro_update.run_macro_update(root, http, lambda: NOW, **kwargs)


def test_crypto_only_mock(tmp_path, recorded):
    assert run(tmp_path, http_session(recorded), ["update"]) == 0
    assert status(tmp_path)["failed_sources"] == []
    assert status(tmp_path)["macro_credit"]["failed_tickers"] == list(TICKERS)
    assert len(list((tmp_path / "data").glob("*.json"))) == 5
    assert not (tmp_path / MACRO_PATH).exists()


@pytest.mark.parametrize("error,attempts", [
    ("HTTP 429", 1), ("HTTP timeout", 2), ("HTTP connection error", 2),
    ("HTTPS certificate verification failed", 1),
])
def test_breaker_and_retention(tmp_path, error, attempts):
    update(tmp_path, client())
    cache = tmp_path / MACRO_PATH
    original = cache.read_bytes()
    mock = client()
    mock.json.side_effect = [chart(t) for t in TICKERS[:2]] + [DataError(error)] * attempts
    result = update(tmp_path, mock)
    assert result["rate_limited"] == (error == "HTTP 429")
    assert result["skipped_tickers"] == list(TICKERS[2 + attempts:])
    assert mock.json.call_count == 2 + attempts
    assert original == cache.read_bytes()


def test_budget(tmp_path):
    result = update(tmp_path, client(), monotonic=Mock(side_effect=[0, 1, 2, 3, 120]))
    assert result["budget_exhausted"] and result["skipped_tickers"] == list(TICKERS[3:])


def test_disabled_then_enabled(monkeypatch, tmp_path):
    mock = client()
    monkeypatch.setenv("FLOWDASH_MACRO", "off")
    cli._run_macro(tmp_path, lambda: NOW, mock)
    mock.json.assert_not_called()
    assert status(tmp_path)["macro_credit"]["disabled"]
    monkeypatch.delenv("FLOWDASH_MACRO")
    cli._run_macro(tmp_path, lambda: NOW, mock)
    assert not status(tmp_path)["macro_credit"]["disabled"]


@pytest.mark.parametrize("content", [
    b'{"schema_version": 2}', b'{"tickers": NaN}', b'{"tickers":', b'{}', b'\xff',
    b'{"schema_version":1,"tickers":{"BIZD":{"fetched_utc":"test","rows":[{"date":"invalid"}]}}}',
    b'{"schema_version":1,"tickers":{"BIZD":{"fetched_utc":"test","rows":'
    b'[{"date":"2026-12-11","status":"final","close":9876.54321,"adjclose":-1}]}}}',
])
def test_bad_cache(tmp_path, content):
    path = tmp_path / MACRO_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    mock = client()
    summary = update(tmp_path, mock)
    assert mock.json.call_count == len(TICKERS)
    assert not summary["error"] and not summary["failed_tickers"]
    assert status(tmp_path)["macro_credit"]["notices"] == [{"code": "macro_cache_reset"}]
    digest = hashlib.sha256(content).hexdigest()[:16]
    backup = path.parent / "snapshots" / str(NOW.astimezone(UTC).date()) / f"corrupt-{digest}.json"
    assert backup.read_bytes() == content
    assert set(read_macro(tmp_path)["tickers"]) == set(TICKERS)
    public = build(tmp_path)
    assert public["data_available"] and public["freshness"]["state"] == "fresh"
    assert [n["code"] for n in public["notices"]] == ["macro_cache_reset"]
    for file in (MACRO_SITE_PATH, STATUS_PATH):
        text = (tmp_path / file).read_text()
        assert "9876.54321" not in text and digest not in text
    assert update(tmp_path, mock)["notices"] == []
    assert list(path.parent.glob("snapshots/*/*.json")) == [backup]


def test_cache_backup_failure_leaves_original(tmp_path, monkeypatch):
    path = tmp_path / MACRO_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(b"broken")
    monkeypatch.setattr(macro_store, "atomic_write", Mock(side_effect=OSError))
    mock = client()
    cli._run_macro(tmp_path, lambda: NOW, mock)
    mock.json.assert_not_called()
    assert path.read_bytes() == b"broken"
    assert status(tmp_path)["macro_credit"]["error"] == "OSError during macro update"


def test_failed_refetch_after_reset_keeps_last_calculation(tmp_path):
    update(tmp_path, client())
    original = build(tmp_path)
    (tmp_path / MACRO_PATH).write_bytes(b"broken")
    mock = client()
    mock.json.side_effect = DataError("HTTP 429")
    update(tmp_path, mock)
    assert read_macro(tmp_path)["tickers"] == {}
    stale = build(tmp_path, NOW.replace(day=12))
    assert stale["freshness"]["state"] == stale["stress"]["state"] == "stale"
    assert stale["generated_utc"] == original["generated_utc"]
    assert stale["windows"] == original["windows"]
    assert stale["errors"] and stale["notices"][0]["code"] == "macro_cache_reset"
    update(tmp_path, client())
    assert build(tmp_path) == original


@pytest.mark.parametrize("switch", ["off", "on"])
def test_status_failure_isolated(tmp_path, recorded, monkeypatch, switch):
    monkeypatch.setenv("FLOWDASH_MACRO", switch)
    monkeypatch.setattr(macro_update, "write_json", Mock(side_effect=OSError))
    macro_update.record_macro_status(tmp_path, disabled=False)
    monkeypatch.setattr(macro_update, "record_macro_status", Mock(side_effect=RuntimeError))
    monkeypatch.setattr(macro_update, "run_macro_update", Mock(side_effect=RuntimeError))
    assert run(tmp_path, http_session(recorded), ["update"]) == 0
    assert run(tmp_path, http_session(recorded), ["build"]) == 0


def build(root, now=NOW):
    assert cli.main(["build"], root=root, clock=lambda: now) == 0
    return json.loads((root / MACRO_SITE_PATH).read_text(), parse_constant=pytest.fail)


def test_full_contract_and_crypto_independence(tmp_path):
    empty = build(tmp_path)
    assert not empty["data_available"] and empty["stress"]["state"] == "unavailable"
    assert all(w["start"] is w["base_date"] is None for w in empty["windows"].values())
    dashboard = (tmp_path / DASHBOARD_PATH).read_bytes()
    assert not update(tmp_path, client())["failed_tickers"]
    original = (tmp_path / MACRO_PATH).read_bytes()
    update(tmp_path, client())
    assert original == (tmp_path / MACRO_PATH).read_bytes()
    data = build(tmp_path)
    assert set(data) == set(empty)
    assert data["stress"]["available_signals"] == 4
    assert data["stress"]["computed_state"] == data["stress"]["state"]
    assert (tmp_path / DASHBOARD_PATH).read_bytes() == dashboard
    for w in data["windows"].values():
        assert w["start"] == w["base_date"] == w["dates"][0]
        assert set(w["rebased"]) == set(TICKERS)
        assert set(w["ratios"]) == {"BIZD_XLF", "HYG_IEI"}
        for line in [*w["rebased"].values(), *w["ratios"].values()]:
            assert len(line) == len(w["dates"]) and line[0] == 100
        assert not w["insufficient"]
        for t in TICKERS:
            assert -1 <= w["drawdown"][t] <= 0
            assert w["excess_vs_spy"][t] == pytest.approx(w["window_return"][t] - w["window_return"]["SPY"], abs=1.5e-6)


def test_no_raw_fields_or_values_under_any_key(tmp_path):
    update(tmp_path, client())
    data = build(tmp_path)
    doc = read_macro(tmp_path)
    raw = {row[key] for entry in doc["tickers"].values() for row in entry["rows"]
           for key in ("close", "adjclose")}

    def inspect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                assert not any(word in key.lower() for word in
                               ("open", "close", "price", "volume", "dividend", "split", "quote", "ohlc"))
                assert key not in ("high", "low", "rows")
                inspect(item)
        elif isinstance(value, list):
            for item in value:
                inspect(item)
        else:
            assert value not in raw

    inspect(data)
    inspect(status(tmp_path)["macro_credit"])
    # A complete public document must be invariant to a change of dollar units
    # on even a single leg, including prices converted to strings or rounded.
    for row in doc["tickers"]["BIZD"]["rows"]:
        for key in ("close", "adjclose"):
            row[key] = str(Decimal(str(row[key])) * Decimal("1.234"))
    assert make_macro(doc, status(tmp_path), NOW) == data


def test_partial_stale_and_unknown(tmp_path):
    now = NOW.replace(hour=10)
    macro_update.run_macro_update(tmp_path, client(), lambda: now)
    data = build(tmp_path, now)
    assert data["asof"] == str(DAYS[-2])
    assert all(t["has_partial_bar"] and t["latest_date"] == str(DAYS[-2]) for t in data["tickers"])
    stale = build(tmp_path, datetime(2026, 12, 16, tzinfo=ET))
    assert stale["stress"]["state"] == "stale"
    assert stale["stress"]["computed_state"] == data["stress"]["state"]
    unknown = build(tmp_path, datetime(2031, 1, 1, tzinfo=ET))
    assert not unknown["data_available"] and unknown["freshness"]["state"] == "unknown"
    assert unknown["notices"][0]["code"] == "calendar_unavailable"
    assert all(m["value"] is None for m in unknown["kpis"].values())


def test_late_noncore(tmp_path):
    update(tmp_path, client())
    doc = read_macro(tmp_path)
    doc["tickers"]["OWL"]["rows"].pop()
    data = make_macro(doc, {}, NOW)
    assert data["asof"] == str(DAYS[-1])
    owl = next(t for t in data["tickers"] if t["ticker"] == "OWL")
    assert owl["stale"] and owl["return_30d"] is None
    assert data["stress"]["available_signals"] == 3
    assert data["windows"]["90"]["rebased"]["OWL"][-1] is None
    assert data["windows"]["90"]["rebased"]["OWL"][-2] is not None


@pytest.mark.parametrize("disabled", [False, True])
def test_macro_build_failure_and_recovery(tmp_path, monkeypatch, disabled):
    update(tmp_path, client())
    original = build(tmp_path)
    with monkeypatch.context() as m:
        if disabled:
            m.setenv("FLOWDASH_MACRO", "off")
        else:
            m.setattr(macro_build, "run_macro_build", Mock(side_effect=RuntimeError("close 9876.54321")))
        stale = build(tmp_path, NOW.replace(day=12))
        assert stale == build(tmp_path, NOW.replace(day=13))
        assert stale["freshness"] == {**original["freshness"], "state": "stale", "failed": True}
        assert stale["stress"] == {**original["stress"], "state": "stale", "label": "資料過期"}
        assert stale["errors"] == [{"ticker": "Macro", "message": "已停用" if disabled else "建置失敗",
                                    "last_success_utc": original["freshness"]["last_success_utc"]}]
        assert stale == {**original, "freshness": stale["freshness"], "stress": stale["stress"],
                         "errors": stale["errors"]}
        health = status(tmp_path)["macro_credit"]
        assert health["disabled"] if disabled else health["build_error"]
        assert "9876.54321" not in json.dumps(health)
    assert build(tmp_path) == original
    assert status(tmp_path)["macro_credit"].get("build_error") is None
    assert not status(tmp_path)["macro_credit"]["disabled"]


@pytest.mark.parametrize("disabled", [False, True])
def test_stale_without_previous_build(tmp_path, monkeypatch, disabled):
    if disabled:
        monkeypatch.setenv("FLOWDASH_MACRO", "off")
    else:
        monkeypatch.setattr(macro_build, "run_macro_build", Mock(side_effect=RuntimeError))
    data = build(tmp_path)
    assert not data["data_available"] and data["errors"]
    assert data["freshness"]["state"] == data["stress"]["state"] == "stale"
    assert all(not w["dates"] for w in data["windows"].values())


def test_unreadable_public_file_survives_failed_build(tmp_path, monkeypatch):
    path = tmp_path / MACRO_SITE_PATH
    path.parent.mkdir(parents=True)
    path.write_text('{"incomplete":')
    monkeypatch.setattr(macro_build, "run_macro_build", Mock(side_effect=RuntimeError))
    assert cli.main(["build"], root=tmp_path, clock=lambda: NOW) == 0
    assert path.read_text() == '{"incomplete":'
    assert status(tmp_path)["macro_credit"]["build_error"]


def test_crypto_build_failure_still_builds_macro(tmp_path):
    update(tmp_path, client())
    (tmp_path / "data/fng.json").write_text('{"rows":NaN}')
    assert cli.main(["build"], root=tmp_path, clock=lambda: NOW) == 1
    assert status(tmp_path)["build_error"]
    assert (tmp_path / MACRO_SITE_PATH).exists()


def test_offline_integration(tmp_path):
    # Use the private capture when present. Clean checkouts use synthetic test data.
    raw = Path(__file__).parent / "fixtures/recorded/raw"
    mock = client()
    if all((raw / f"yahoo_chart_{t}.json").exists() for t in TICKERS):
        def serve(url, params):
            ticker = url.split("/")[-1]
            return json.loads((raw / f"yahoo_chart_{ticker}.json").read_text())
        mock.json.side_effect = serve
    assert not update(tmp_path, mock)["failed_tickers"]
    result = build(tmp_path)
    assert result["asof"] == str(NOW.date())
    assert len(result["stress"]["history"]) > 85
    assert result["stress"]["available_signals"] == 4


@pytest.mark.parametrize("command", [["update"], ["backfill", "--days", "5"]])
def test_daily_cli_end_to_end(tmp_path, recorded, command):
    # Drive both CLI operations through the same mock transport as crypto.
    session = http_session(recorded)
    serve_crypto = session.get.side_effect

    def serve(url, **kwargs):
        if not url.startswith("https://query1.finance.yahoo.com/"):
            return serve_crypto(url, **kwargs)
        response = Mock(status_code=200)
        response.json.return_value = chart(url.split("/")[-1])
        return response

    session.get.side_effect = serve
    assert run(tmp_path, session, command) == 0
    assert status(tmp_path)["failed_sources"] == []
    assert not status(tmp_path)["macro_credit"]["failed_tickers"]
    assert run(tmp_path, session, ["build"]) == 0
    data = json.loads((tmp_path / MACRO_SITE_PATH).read_text())
    assert data["data_available"] and data["asof"] == str(DAYS[-2])
    assert data["stress"]["available_signals"] == 4


def test_unsanitized_provider_error_never_reaches_public_files(tmp_path):
    mock = client()
    mock.json.side_effect = DataError("provider body 9876.54321")
    update(tmp_path, mock)
    build(tmp_path)
    for path in (STATUS_PATH, MACRO_SITE_PATH):
        assert "9876.54321" not in (tmp_path / path).read_text()


def test_git_ignores_private_captures_and_backups(tmp_path):
    from subprocess import run

    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"
    (tmp_path / ".gitignore").write_bytes(gitignore.read_bytes())
    run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for path in [MACRO_PATH, "data/macro_raw/snapshots/2026-12-11/revised.json",
                 "tests/fixtures/recorded/raw/yahoo_chart_IEI.json"]:
        run(["git", "check-ignore", "-q", path], cwd=tmp_path, check=True)
    assert run(["git", "check-ignore", "-q", MACRO_SITE_PATH], cwd=tmp_path).returncode == 1
