"""Build the public, derived-only macro contract. Never serialize source rows."""
from decimal import Decimal, ROUND_HALF_EVEN

from . import macro_compute as calc
from . import macro_config as config
from .calendar import CLOSURES, expected_equity_date
from .macro_store import final_closes, read_macro
from .model import DAY, iso_utc
from .store import read_json, write_json
from .update import STATUS_PATH

MACRO_SITE_PATH = "site/data/macro_credit.json"
LABELS = {"calm": "平穩", "watch": "留意", "stress": "承壓",
          "unavailable": "資料不足", "stale": "資料過期"}
NOTICES = {
    "macro_cache_reset": "本機快取損壞，已備份並重新抓取資料",
    "macro_adj_rebased": "調整基準已更新",
    "macro_history_revised": "歷史資料已修訂",
    "macro_missing_bars": "部分交易日缺資料",
    "macro_duplicate_bar": "已採末日最後一筆有效資料",
    "macro_event_unverified": "配息或分割缺少可比的定稿資料",
    "calendar_unavailable": "NYSE 交易日曆未涵蓋目前日期",
}
METHODOLOGY = [
    {"label": "日期與基準", "text": "美東交易日 18:00 後定稿。以 BIZD、XLF、SPY、HYG、IEI 最新共同定稿日為終點。往前推指定日曆天數，遇休市回到前一交易日。"},
    {"label": "報酬與回撤", "text": "以除息及分割調整價計算。回撤為期末相對期間最高點的變化。起訖缺值或有效樣本未達 90% 時不計算，圖表缺日斷線。"},
    {"label": "籃子超額", "text": "ARCC、OWL、ARES、APO 的 30 日報酬等權平均減去同期 SPY 報酬，缺任一檔即不計算。"},
    {"label": "壓力燈號", "text": "至少需 3 項訊號。2 項承壓才顯示承壓，1 項承壓或至少 2 項留意則顯示留意。各訊號回升超過門檻的 80% 才降級。"},
]


def _number(value, unit=Decimal("0.000001")):
    if value is not None:
        return float(value.quantize(unit, rounding=ROUND_HALF_EVEN))


def _date(day):
    return day.isoformat() if day else None


def _window(series, ratios, end, width):
    points = calc.window_points(end, width)
    returns = {t: calc.window_return(values, points) for t, values in series.items()}

    def indices(values):
        return [_number(value, Decimal("0.001")) for value in calc.rebased(values, points)]

    base = _date(points[0]) if points else None
    return {
        "start": base, "end": _date(end), "base_date": base,
        "expected_trading_days": len(points), "dates": list(map(str, points)),
        "rebased": {t: indices(values) for t, values in series.items()},
        "ratios": {k: indices(values) for k, values in ratios.items()},
        "window_return": {t: _number(v) for t, v in returns.items()},
        "excess_vs_spy": {t: _number(calc.excess(v, returns["SPY"])) for t, v in returns.items()},
        "drawdown": {t: _number(calc.drawdown_from_high(v, points)[0]) for t, v in series.items()},
        "observed_days": {t: sum(d in v for d in points) for t, v in series.items()},
        "insufficient": [t for t, v in returns.items() if v is None],
    }


def _stress(series, ratios, common, windows, freshness):
    metrics, high, levels, history, previous, changed = calc.replay(series, ratios, common)
    computed = calc.stress_state(levels.values())
    state = "stale" if common and freshness == "stale" else computed
    kpis, signals = {}, []
    for key, (label, watch, stress) in config.STRESS_RULES.items():
        value = metrics[key]
        window = windows["130" if key == "bizd_drawdown_130d" else "30"]
        metric = {"value": _number(value), "base_date": window["base_date"], "end_date": window["end"]}
        kpis[key] = metric
        signals.append({
            **metric, "key": key, "label": label, "unit": "fraction",
            "watch": _number(watch), "stress": _number(stress),
            "raw_level": calc.signal_level(value, watch, stress), "level": levels[key],
            "available": value is not None, "reason": "樣本不足或缺資料" if value is None else None,
        })
    kpis["bizd_drawdown_130d"]["high_date"] = _date(high)
    kpis["basket_excess_30d"]["members"] = list(config.BASKET)
    return kpis, {
        "state": state, "label": LABELS[state], "asof": windows["30"]["end"],
        "computed_state": computed, "computed_label": LABELS[computed],
        "previous_state": previous, "changed_on": changed,
        "available_signals": sum(v is not None for v in levels.values()),
        "signals": signals, "history": history,
    }


def make_macro(document, status, now):
    entries = document["tickers"]
    health = status.get("macro_credit", {})
    expected = expected_equity_date(now)
    # The browser only needs nearby closures to check the last two sessions
    # during the 36 hours before the document expires unconditionally.
    closures = [str(d) for d in sorted(CLOSURES) if expected and abs(d - expected) <= 7 * DAY]
    series = {t: final_closes(entries[t]) if t in entries else {} for t in config.TICKERS}
    common = calc.common_dates(series, expected)
    end = common[-1] if common else None
    ratios = {k: calc.ratio_closes(series[a], series[b]) for k, (a, b) in config.PAIRS.items()}
    failures = set(health.get("failed_tickers", [])) | set(health.get("skipped_tickers", []))
    failed = bool(health.get("error") or failures.intersection(config.CORE))
    freshness = calc.macro_freshness(end, now, failed)
    windows = {str(w): _window(series, ratios, end, w) for w in config.WINDOWS}
    kpis, stress = _stress(series, ratios, common, windows, freshness)

    tickers, notices, errors = [], [], []
    if any(n["code"] == "macro_cache_reset" for n in health.get("notices", [])):
        notices.append({"code": "macro_cache_reset", "label": NOTICES["macro_cache_reset"]})
    if not expected:
        notices.append({"code": "calendar_unavailable", "label": NOTICES["calendar_unavailable"]})
    if health.get("error"):
        errors.append({"ticker": "Yahoo", "message": "更新失敗", "last_success_utc": health.get("last_success_utc")})
    for group, symbols in config.GROUPS.items():
        for t in symbols:
            info = health.get("tickers", {}).get(t, {})
            success = info.get("last_success_utc")
            error = info.get("error")
            if error:
                errors.append({"ticker": t, "message": error, "last_success_utc": success})
            codes = {item["code"] for item in info.get("warnings", [])}
            for code in sorted(codes & NOTICES.keys()):
                notices.append({"ticker": t, "code": code, "label": NOTICES[code]})
            latest = max(series[t], default=None)
            rows = entries.get(t, {}).get("rows", [])
            tickers.append({
                "ticker": t, "group": group, "latest_date": _date(latest),
                "latest_status": "final" if latest else None,
                "has_partial_bar": bool(rows and rows[-1]["status"] == "partial"),
                "last_success_utc": success, "error": error,
                "stale": latest is None or bool(expected and latest < expected),
                "return_30d": windows["30"]["window_return"][t],
                "excess_30d_vs_spy": windows["30"]["excess_vs_spy"][t],
            })
    return {
        "schema_version": 1, "rules_version": config.RULES_VERSION, "generated_utc": iso_utc(now),
        "data_available": bool(common), "asof": _date(end), "expected_date": _date(expected),
        "freshness": {"state": freshness, "latest_common_date": _date(end),
                      "expected_date": _date(expected), "failed": failed,
                      "nyse_closures": closures,
                      "last_success_utc": health.get("last_success_utc")},
        "window_basis": "calendar_days", "windows_available": list(config.WINDOWS),
        "default_window": config.DEFAULT_WINDOW, "stress": stress, "kpis": kpis,
        "tickers": tickers, "windows": windows, "errors": errors, "notices": notices,
        "sources": [{"label": "Yahoo Finance", "url": "https://finance.yahoo.com/"}],
        "methodology": METHODOLOGY,
        "disclaimer": "本區塊僅提供市場代理指標，資料可能延遲或修訂，非投資建議。",
    }


def run_macro_build(root, now):
    payload = make_macro(read_macro(root), read_json(root / STATUS_PATH, {}), now)
    # A partial refetch after a reset may have no common core date yet.
    if not payload["data_available"] and payload["freshness"]["failed"]:
        previous = read_json(root / MACRO_SITE_PATH, {})
        if previous.get("data_available"):
            _set_stale(previous)
            previous["errors"] = payload["errors"]
            previous["notices"] = payload["notices"]
            payload = previous
    write_json(root / MACRO_SITE_PATH, payload)
    return payload


def _set_stale(payload):
    payload["freshness"].update(state="stale", failed=True)
    payload["stress"].update(state="stale", label=LABELS["stale"])


def mark_macro_stale(root, now, *, disabled=False):
    """Keep the last public calculations and timestamp, even without a usable cache."""
    path = root / MACRO_SITE_PATH
    missing = object()
    payload = read_json(path, missing)
    if payload is missing:
        payload = make_macro({"tickers": {}}, {}, now)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return
    _set_stale(payload)
    errors = [e for e in payload["errors"] if e["ticker"] != "Macro"]
    errors.append({"ticker": "Macro", "message": "已停用" if disabled else "建置失敗",
                   "last_success_utc": payload["freshness"].get("last_success_utc")})
    payload["errors"] = errors
    write_json(path, payload)
