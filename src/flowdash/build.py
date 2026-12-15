from datetime import UTC, date, datetime

from . import compute
from .calendar import calendar_known, expected_etf_date
from .model import DAY, iso_utc
from .sources import binance, bybit, defillama_stables as stable, farside, fng
from .store import SERIES, read_json, read_rows, write_json
from .update import STATUS_PATH

DASHBOARD_PATH = "site/data/dashboard.json"
SOURCE_LABELS = {
    "etf_flows": "BTC 現貨 ETF",
    "stablecoins": "穩定幣流通量",
    "fng": "恐懼貪婪指數",
    "btc_price": "BTC 價格",
    "funding": "永續資金費率",
}
SOURCE_LINKS = [
    {"label": "Farside Investors", "url": farside.URL},
    {"label": "DeFiLlama", "url": stable.URL},
    {"label": "Alternative.me", "url": fng.URL},
    {"label": "Binance 現貨", "url": binance.PRICE_URL},
    {"label": "Binance 永續", "url": binance.FUNDING_URL},
    {"label": "Bybit 永續價格", "url": bybit.PRICE_URL},
    {"label": "Bybit 永續費率", "url": bybit.FUNDING_URL},
]
METHODOLOGY = [
    {"label": "ETF", "text": "以美東交易日標示。次日 01:00 ET 後才認定 final。部分公布時先加總已公布的基金，近 30 個日曆日累計會標示含暫定值。交易日整天缺資料時，累計留白。"},
    {"label": "穩定幣", "text": "以 UTC 日標示。日淨流量為 USD 流通量日差，30D 為當日減去 30 日前存量，期間須連續。Others 為 Total 減 USDT 與 USDC，涵蓋 CDP 與合成穩定幣。"},
    {"label": "雙通道", "text": "以 ETF 與 USDT＋USDC 的 30D 變化衡量資金環境。各通道採各自最新 final 日，任一通道絕對值小於或等於 US$0.50B 時為中性。"},
    {"label": "時間與價格", "text": "ETF 和 BTC 價格依日期標籤對齊，涵蓋時段有差異。價格主來源為 Binance 現貨 BTCUSDT，Bybit 備援採永續合約，可能出現基差。穩定幣和價格在 UTC 次日 01:00 前標為暫定。"},
    {"label": "恐懼貪婪指數", "text": "UTC 當日取得即為 final，30D 為連續 30 個日曆日的算術平均。"},
    {"label": "資金費率", "text": "同一交易所的 UTC 日結算間隔限 1、2、4 或 8 小時，且須合計 24 小時。日費率加總後乘以 365 得簡單年化，7D 平均只採有完整費率的日期。"},
]
WARNING_LABELS = {
    "unknown_row": "Farside 出現未辨識的表格列",
    "sum_check_failed": "ETF 的基金加總與來源 Total 有差異",
    "historical_drift": "發現覆寫窗外的歷史差異",
    "final_revision": "來源修正已定稿的觀測值",
    "methodology_shift": "穩定幣歷史已備份並依新口徑重寫",
    "provider_fallback": "本次使用 Bybit 備援",
    "funding_timestamp_anomaly": "資金費率時間戳超出整點容差",
    "funding_interval_anomaly": "資金費率結算間隔異常",
    "funding_switch_blocked": "備援的結算時段不同，保留既有來源",
    "anomaly": "穩定幣日變動超過異常門檻",
}


def _latest(series, condition):
    return next((row for row in reversed(series) if condition(row)), None)


def _runtime_summary(data, status, now):
    sources = status.get("sources", {})
    badges, errors, notices, success_times = {}, [], [], []
    for key, rows in data.items():
        entry = sources.get(key, {})
        last_success = entry.get("last_success_utc")
        if last_success:
            success_times.append(last_success)
        success_times.extend(row["fetched_utc"] for row in rows if row.get("fetched_utc"))
        eligible = [row for row in rows if row["status"] == "final"] if key == "etf_flows" else rows
        time_key = "funding_time_utc" if key == "funding" else "date"
        observed = max((row[time_key] for row in eligible), default=None)
        failed = bool(entry.get("error"))
        badges[key] = {
            "label": SOURCE_LABELS[key], "state": compute.freshness(key, observed, now, failed),
            "latest_observation": observed or None, "last_success_utc": last_success, "failed": failed,
            "expected_date": (
                str(expected) if key == "etf_flows" and (expected := expected_etf_date(now)) else None
            ),
        }
        if failed:
            errors.append({
                "source": key, "label": SOURCE_LABELS[key],
                "message": entry["error"], "last_success_utc": last_success,
            })
        for code, title in WARNING_LABELS.items():
            events = [event for event in entry.get("warnings", []) if event["code"] == code]
            if events:
                notices.append({"source": key, "code": code, "label": title, "count": len(events)})
    return badges, errors, notices, max(success_times, key=datetime.fromisoformat, default=None)


def make_dashboard(data, status, now):
    now = now.astimezone(UTC)
    end, start = now.date(), now.date() - 89 * DAY
    series = {
        "etf_flows": compute.etf_series(data["etf_flows"], start, end, now=now),
        "stablecoins": compute.stable_series(data["stablecoins"], start, end),
        "fng": compute.fng_series(data["fng"], start, end),
        "btc_price": compute.price_series(data["btc_price"], start, end),
        "funding": compute.funding_series(data["funding"], start, end),
    }
    last_etf = max((row["date"] for row in data["etf_flows"] if row["status"] == "final"
                    and row["total_usd_m"] is not None), default=None)
    latest_etf = None
    if last_etf:
        day = date.fromisoformat(last_etf)
        latest_etf = compute.etf_series(data["etf_flows"], day, day, now=now)[0]
    display_etf = _latest(series["etf_flows"], lambda row: row["daily_usd_m"] is not None
                          or row.get("provisional_total_usd_m") is not None) or latest_etf
    last_stable = max((row["date"] for row in data["stablecoins"] if row["status"] == "final"),
                      default=None)
    latest_stable = None
    if last_stable:
        day = date.fromisoformat(last_stable)
        latest_stable = compute.stable_series(data["stablecoins"], day, day)[0]

    badges, errors, notices, last_updated = _runtime_summary(data, status, now)
    if not calendar_known(end) or not calendar_known(start):
        notices.append({"source": "etf_flows", "code": "calendar_unavailable", "count": 1,
                        "label": "部分日期超出內建 NYSE 日曆範圍（2024–2030）"})
    return {
        "schema_version": 1, "generated_utc": iso_utc(now), "last_updated_utc": last_updated,
        "range": {"start": str(start), "end": str(end), "days": 90},
        "data_available": any(data.values()), "series": series,
        "kpis": {
            "etf_flows": display_etf, "stablecoins": latest_stable,
            "fng": _latest(series["fng"], lambda row: row["value"] is not None),
            "btc_price": _latest(series["btc_price"], lambda row: row["close"] is not None),
            "funding": _latest(series["funding"], lambda row: row["apr"] is not None),
            "dual_channel": compute.dual_channel(latest_etf, latest_stable),
        },
        "badges": badges, "errors": errors, "notices": notices,
        "sources": SOURCE_LINKS, "methodology": METHODOLOGY,
    }


def run_build(root, now):
    data = {name: read_rows(root, name) for name in SERIES}
    status = read_json(root / STATUS_PATH, {})
    result = make_dashboard(data, status, now)
    write_json(root / DASHBOARD_PATH, result)
    return result
