from datetime import date, datetime
from decimal import Decimal

from .model import DAY, FUNDING_INTERVALS, DataError, dates, decimal
from .sources.defillama_stables import COLUMNS


def indexed(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        if value in result:
            raise DataError(f"Duplicate observation on {value}")
        result[value] = row
    return result


def full_coverage(name, old, new, window):
    if not new or len(new) < len(old):
        raise DataError(f"Full-history response has {len(new)} rows, previously {len(old)}")
    for key in sorted(window & old.keys()):
        if old[key]["status"] == "final" and key not in new:
            raise DataError(f"Full-history response missing final date {key}")
    if name == "stablecoins":
        for field in COLUMNS:
            if sum(row[field] is not None for row in new.values()) < sum(
                row[field] is not None for row in old.values()
            ):
                raise DataError(f"Full-history response lost coverage for {field}")
        for key in sorted(old.keys() & new.keys()):
            if old[key]["status"] == "final" and any(
                old[key][field] is not None and new[key][field] is None for field in COLUMNS
            ):
                raise DataError(f"Full-history response lost a stablecoin value on {key}")


def limited_coverage(rows, today, lookback, *, funding=False):
    key = "funding_time_utc" if funding else "date"
    observed = {date.fromisoformat(row[key][:10]) for row in rows}
    required = set(dates(today - lookback * DAY, today - DAY))
    missing = sorted(required - observed)
    if not rows or missing or max(observed) < today - DAY:
        detail = str(missing[0]) if missing else str(today - DAY)
        raise DataError(f"Insufficient date coverage (required through yesterday, missing {detail})")


def circulation(row):
    if row is None:
        return dict.fromkeys(("total", "usdt", "usdc", "others", "fiat"))
    total, usdt, usdc = (decimal(row[key]) if row[key] is not None else None for key in COLUMNS)
    fiat = usdt + usdc if None not in (usdt, usdc) else None
    others = total - fiat if None not in (total, fiat) else None
    if others is not None and others < 0:
        raise DataError(f"DeFiLlama Others < 0 on {row['date']}")
    return {"total": total, "usdt": usdt, "usdc": usdc, "others": others, "fiat": fiat}


def stable_jump(old, new):
    changes = {}
    for field in COLUMNS:
        if None in (old[field], new[field]):
            continue
        before, after = decimal(old[field]), decimal(new[field])
        delta = after - before
        if abs(delta) > max(Decimal(1_000_000), abs(before) * Decimal("0.0001")):
            changes[field] = float(delta)
    return changes


def stable_anomalies(current, changes):
    limits = {
        "total": (2_000_000_000, "0.01"), "others": (500_000_000, "0.03"),
        "usdt": (0, "0.01"), "usdc": (0, "0.01"),
    }
    return [
        name for name, (minimum, fraction) in limits.items()
        if changes[name] is not None and current[name] is not None
        and abs(changes[name]) > max(Decimal(minimum), current[name] * Decimal(fraction))
    ]


def complete_funding_day(rows):
    if not rows or len({row["source"] for row in rows}) != 1:
        return False
    intervals = [row["interval_h"] for row in rows]
    if any(interval not in FUNDING_INTERVALS for interval in intervals) or sum(intervals) != 24:
        return False
    times = [datetime.fromisoformat(row["funding_time_utc"]) for row in rows]
    return len({time.date() for time in times}) == 1 and all(
        (right - left).total_seconds() == interval * 3600
        for left, right, interval in zip(times, times[1:], intervals[1:])
    )


def funding_days(rows):
    days = {}
    for row in sorted(rows, key=lambda row: row["funding_time_utc"]):
        days.setdefault(row["funding_time_utc"][:10], []).append(row)
    return days
