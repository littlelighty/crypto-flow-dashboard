from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from .calendar import calendar_known, expected_etf_date, is_trading_day, previous_trading_day
from .model import DAY, dates, decimal, etf_gate
from .sources.farside import active_funds, provisional_fields
from .validate import circulation, complete_funding_day, funding_days, stable_anomalies

MILLION = 1_000_000
BILLION = 1_000_000_000
COMPONENTS = tuple(circulation(None))


def _number(value, divisor=1):
    return None if value is None else float(value / divisor)


def _indexed_days(rows):
    return {date.fromisoformat(row["date"]): row for row in rows}


def etf_series(rows, start, end, *, now=None):
    by_date = _indexed_days(rows)
    result = []

    # Older snapshots only store by_fund. Derive the display fields in memory.
    active = {row["date"]: funds for row, funds in active_funds(by_date.values())
              if row["status"] == "partial"}
    partials = {
        day: row if "provisional_total_usd_m" in row else provisional_fields(active.get(row["date"], {}))
        for day, row in by_date.items() if row["status"] == "partial"
    }
    values = {day: row["total_usd_m"] for day, row in by_date.items() if row["status"] == "final"}
    values.update({day: row["provisional_total_usd_m"] for day, row in partials.items()})

    def before_gate(day):
        return now is not None and now < etf_gate(day)

    for day in dates(start, end):
        first = day - 29 * DAY
        trading = [candidate for candidate in dates(first, day) if is_trading_day(candidate)]
        incomplete = [candidate for candidate in trading if values.get(candidate) is None]
        known = calendar_known(first) and calendar_known(day)
        total = None
        if known and trading and not incomplete:
            total = sum(decimal(values[candidate]) for candidate in trading)
        provisional = total is not None and any(candidate in partials for candidate in trading)
        row = by_date.get(day)
        if not calendar_known(day):
            status = "calendar_unavailable"
        elif not is_trading_day(day):
            status = "closed"
        elif row is not None:
            status = row["status"]
        else:
            status = "pending" if before_gate(day) else "missing"
        result.append({
            "date": str(day), "status": status,
            "daily_usd_m": row["total_usd_m"] if status == "final" else None,
            **({key: partials[day][key] for key in ("provisional_total_usd_m", "missing_funds")}
               if status == "partial" else {}),
            "rolling_30d_usd_b": _number(total, 1000),
            **({"rolling_30d_includes_provisional": True} if provisional else {}),
            "window_start": str(first), "trading_days": len(trading) if known else None,
            "missing_dates": [str(candidate) for candidate in incomplete if not before_gate(candidate)],
            "calendar_known": known,
        })
    return result


def _stable_point(day, by_date, levels):
    row = by_date.get(day)
    status = row["status"] if row else "missing"
    current = levels.get(day, circulation(None))
    window = list(dates(day - 30 * DAY, day))
    daily, rolling, missing = {}, {}, {}

    def unusable(candidate, component):
        return (
            candidate not in by_date or levels[candidate][component] is None
            or (candidate != day and by_date[candidate]["status"] != "final")
        )

    for component in COMPONENTS:
        yesterday, first = day - DAY, window[0]
        unavailable = [candidate for candidate in window if unusable(candidate, component)] if row else []
        daily[component] = None
        rolling[component] = None
        if row and not unusable(day, component) and not unusable(yesterday, component):
            daily[component] = current[component] - levels[yesterday][component]
        if row and not unavailable:
            rolling[component] = current[component] - levels[first][component]
        if unavailable:
            missing[component] = [str(candidate) for candidate in unavailable]
    return {
        "date": str(day), "status": status, "window_start": str(day - 29 * DAY),
        "baseline_date": str(window[0]), "missing_30d_dates": missing,
        "circulation_usd_b": {name: _number(value, BILLION) for name, value in current.items()},
        "daily_usd_m": {name: _number(value, MILLION) for name, value in daily.items()},
        "rolling_30d_usd_b": {name: _number(value, BILLION) for name, value in rolling.items()},
        "anomaly": stable_anomalies(current, daily),
    }


def stable_series(rows, start, end):
    by_date = _indexed_days(rows)
    levels = {day: circulation(row) for day, row in by_date.items()}
    return [_stable_point(day, by_date, levels) for day in dates(start, end)]


def fng_series(rows, start, end):
    by_date = _indexed_days(rows)
    result = []
    for day in dates(start, end):
        row = by_date.get(day, {})
        values = [by_date.get(item, {}).get("value") for item in dates(day - 29 * DAY, day)]
        result.append({
            "date": str(day), "status": row.get("status", "missing"), "value": row.get("value"),
            "classification": row.get("classification"),
            "mean_30d": None if None in values else sum(values) / 30,
        })
    return result


def price_series(rows, start, end):
    by_date = _indexed_days(rows)
    return [
        {"date": str(day), **{field: by_date.get(day, {}).get(field) for field in ("open", "close", "source")},
         "status": by_date.get(day, {}).get("status", "missing")}
        for day in dates(start, end)
    ]


def funding_series(rows, start, end):
    grouped = funding_days(rows)
    valid = {
        day: sum((decimal(row["rate"]) for row in settlements), Decimal(0))
        for day, settlements in grouped.items() if complete_funding_day(settlements)
    }
    result = []
    for day in dates(start, end):
        key = str(day)
        settlements = grouped.get(key, [])
        providers = {row["source"] for row in settlements}
        provider = next(iter(providers)) if len(providers) == 1 else None
        rate = valid.get(key)
        weekly = [valid[str(item)] * 365 for item in dates(day - 6 * DAY, day) if str(item) in valid]
        result.append({
            "date": key, "source": provider, "settlements": len(settlements),
            "status": "final" if rate is not None else ("incomplete" if settlements else "missing"),
            "daily_rate": _number(rate), "apr": _number(rate * 365 if rate is not None else None),
            "avg_apr_7d": _number(sum(weekly) / len(weekly) if weekly else None),
            "valid_days_7d": len(weekly),
        })
    return result


CHANNEL_LABELS = {
    "unavailable": "資料不完整",
    "neutral": "中性（近零）",
    "inflow": "雙通道淨流入",
    "outflow": "雙通道淨流出",
    "divergent": "通道分歧",
}


def dual_channel(etf, stable):
    etf_value = etf["rolling_30d_usd_b"] if etf and not etf.get("rolling_30d_includes_provisional") else None
    stable_value = stable["rolling_30d_usd_b"]["fiat"] if stable else None
    threshold = 0.5
    if None in (etf_value, stable_value):
        state = "unavailable"
    elif min(abs(etf_value), abs(stable_value)) <= threshold:
        state = "neutral"
    elif etf_value > 0 and stable_value > 0:
        state = "inflow"
    elif etf_value < 0 and stable_value < 0:
        state = "outflow"
    else:
        state = "divergent"
    return {
        "state": state, "label": CHANNEL_LABELS[state], "neutral_threshold_usd_b": threshold,
        "etf": {
            "value_usd_b": etf_value, "start": etf["window_start"] if etf else None,
            "end": etf["date"] if etf else None, "trading_days": etf["trading_days"] if etf else None,
        },
        "stablecoins": {
            "value_usd_b": stable_value, "start": stable["window_start"] if stable else None,
            "end": stable["date"] if stable else None, "baseline": stable["baseline_date"] if stable else None,
        },
    }


def freshness(name, latest, now, failed=False):
    if latest is None:
        state = "stale"
    elif name == "etf_flows":
        expected = expected_etf_date(now)
        observed = date.fromisoformat(latest)
        if expected is None:
            state = "unknown"
        elif observed >= expected:
            state = "fresh"
        elif observed == previous_trading_day(expected):
            state = "delayed"
        else:
            state = "stale"
    elif name == "funding":
        age = now - datetime.fromisoformat(latest)
        state = "fresh" if age <= timedelta(hours=12) else (
            "delayed" if age <= timedelta(hours=24) else "stale"
        )
    else:
        age = (now.astimezone(UTC).date() - date.fromisoformat(latest)).days
        state = "fresh" if age <= 1 else ("delayed" if age == 2 else "stale")
    if failed and state in ("fresh", "unknown"):
        return "delayed"
    return state
