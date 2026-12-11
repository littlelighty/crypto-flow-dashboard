import hashlib
import json
import os
import tempfile
from datetime import UTC, date, datetime
from decimal import Decimal

from .model import DAY, FUNDING_INTERVALS, FUNDING_WINDOW, DataError, decimal, midnight
from .sources import binance, defillama_stables as stable, farside, fng
from .validate import circulation, complete_funding_day, full_coverage, funding_days, indexed, stable_jump

SERIES = {
    "etf_flows": ("farside", farside.URL, "USD_m", "US/Eastern trading day"),
    "stablecoins": ("defillama", stable.URL, "USD", "UTC day"),
    "fng": ("alternative.me", fng.URL, "index_0_100", "UTC day"),
    "btc_price": ("binance", binance.PRICE_URL, "USDT", "UTC day"),
    "funding": ("binance", binance.FUNDING_URL, "rate_fraction", "UTC settlement hour"),
}
FINAL = "final"


def _reject_constant(value):
    raise DataError(f"Invalid JSON number {value}")


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except FileNotFoundError:
        return default


def atomic_write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        temporary = stream.name
        try:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def write_json(path, document):
    data = json.dumps(document, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"
    atomic_write(path, data.encode("utf-8"))


def read_rows(root, name):
    document = read_json(root / "data" / f"{name}.json", None)
    if document is None:
        return []
    if document["schema_version"] != 1 or not isinstance(document["rows"], list):
        raise DataError(f"Unsupported {name} schema")
    return document["rows"]


def write_series(root, name, rows, key):
    source, url, unit, basis = SERIES[name]
    write_json(root / "data" / f"{name}.json", {
        "schema_version": 1, "source": source, "source_url": url, "unit": unit,
        "date_basis": basis, "rows": sorted(rows, key=lambda row: row[key]),
    })


def _window(name, old, incoming, today):
    keys = old.keys() | incoming.keys()
    if name == "etf_flows":
        return set(sorted(keys)[-10:])
    if name == "stablecoins":
        return keys
    length = 2 if name == "fng" else 3
    return {key for key in keys if date.fromisoformat(key) >= today - (length - 1) * DAY}


def _different(before, after, absolute=Decimal(0), fraction=Decimal(0)):
    if None in (before, after):
        return before != after
    old = decimal(before)
    return abs(old - decimal(after)) > max(absolute, abs(old) * fraction)


def _changed_fields(name, old, new):
    if name == "etf_flows":
        tolerance = Decimal("0.05")
        fields = ["total_usd_m"] if _different(old["total_usd_m"], new["total_usd_m"], tolerance) else []
        if old["by_fund"] != new["by_fund"]:
            before, after = old["by_fund"], new["by_fund"]
            fields.extend(f"by_fund.{key}" for key in sorted(before.keys() | after.keys())
                          if _different(before.get(key), after.get(key), tolerance))
        return fields
    if name == "btc_price":
        fields = ["source"] if old["source"] != new["source"] else []
        fields.extend(key for key in ("open", "close")
                      if _different(old[key], new[key], fraction=Decimal("0.0001")))
        return fields
    return [key for key in ("value", "classification") if old[key] != new[key]]


def _same_observation(old, new):
    return old == new or (
        {key: value for key, value in old.items() if key != "fetched_utc"}
        == {key: value for key, value in new.items() if key != "fetched_utc"}
    )


def _changed_row(old, new):
    if old is None:
        return new
    if _same_observation(old, new):
        return old
    if old["status"] == FINAL and new["status"] != FINAL:
        return old
    return new


def _merge_daily(name, old, incoming, window, warn):
    merged = dict(old)
    for key, row in incoming.items():
        before = old.get(key)
        if before is None:
            merged[key] = row
        elif before["status"] == row["status"] == FINAL:
            switched = name == "btc_price" and before["source"] != row["source"]
            if switched and (before["source"] == "binance" or key not in window):
                continue
            fields = _changed_fields(name, before, row)
            if fields:
                warn("final_revision" if key in window else "historical_drift", date=key, fields=fields)
                if key in window:
                    merged[key] = row
        else:
            merged[key] = _changed_row(before, row)
    return merged


def _backup_stable(root, now):
    contents = (root / "data/stablecoins.json").read_bytes()
    directory = root / "data/snapshots" / str(now.date())
    path = directory / "stablecoins.json"
    if path.exists() and path.read_bytes() != contents:
        digest = hashlib.sha256(contents).hexdigest()[:16]
        path = directory / f"stablecoins-{digest}.json"
    if not path.exists():
        atomic_write(path, contents)
    return path.relative_to(root).as_posix()


def _merge_stable(root, old, incoming, now, warn):
    jumps = {}
    for key in sorted(old.keys() & incoming.keys()):
        if old[key]["status"] == incoming[key]["status"] == FINAL:
            changes = stable_jump(old[key], incoming[key])
            if changes:
                jumps[key] = changes
    if jumps:
        if old.keys() - incoming.keys():
            raise DataError("DeFiLlama regime change requires every stored date in the new series")
        if any(row["status"] == FINAL and incoming[key]["status"] != FINAL for key, row in old.items()):
            raise DataError("DeFiLlama regime change would replace a final observation with a provisional one")
        path = _backup_stable(root, now)
        maxima = {
            field: max((abs(changes.get(field, 0)) for changes in jumps.values()), default=0)
            for field in stable.COLUMNS
        }
        warn("methodology_shift", dates=len(jumps), first=min(jumps), last=max(jumps),
             max_abs_delta_usd=maxima, snapshot=path)
    return {**old, **{key: _changed_row(old.get(key), row) for key, row in incoming.items()}}


def _merge_funding(old, incoming, now, warn):
    old_days = funding_days(old.values())
    all_days = dict(old_days)
    cutoff = now - FUNDING_WINDOW
    for day, after in funding_days(incoming.values()).items():
        before = old_days.get(day)
        if before is None:
            all_days[day] = after
            continue
        before_keys = indexed(before, "funding_time_utc")
        after_keys = indexed(after, "funding_time_utc")
        if before[0]["source"] != after[0]["source"]:
            if midnight(date.fromisoformat(day)) < cutoff or not complete_funding_day(after):
                continue
            providers = {"previous_source": before[0]["source"], "provider": after[0]["source"]}
            if before_keys.keys() - after_keys.keys():
                warn("funding_switch_blocked", date=day, **providers)
            else:
                warn("final_revision", date=day, **providers)
                all_days[day] = after
            continue
        combined = dict(before_keys)
        revisions, drifts = [], []
        for key, row in after_keys.items():
            previous = before_keys.get(key)
            if previous is None:
                combined[key] = row
                continue
            point_within = datetime.fromisoformat(key) >= cutoff
            if previous["rate"] != row["rate"] or (
                previous["interval_h"] is not None and row["interval_h"] is not None
                and previous["interval_h"] != row["interval_h"]
            ):
                (revisions if point_within else drifts).append(key)
            if point_within:
                interval = row["interval_h"]
                if interval is None and previous["interval_h"] in FUNDING_INTERVALS:
                    interval = previous["interval_h"]
                combined[key] = {**row, "interval_h": interval}
        if revisions:
            warn("final_revision", date=day, settlements=revisions)
        if drifts:
            warn("historical_drift", date=day, settlements=drifts)
        all_days[day] = list(combined.values())
    return [row for day in all_days.values() for row in day]


def upsert(root, name, rows, now, warn):
    now = now.astimezone(UTC)
    key = "funding_time_utc" if name == "funding" else "date"
    previous = read_rows(root, name)
    old, incoming = indexed(previous, key), indexed(rows, key)
    if not incoming:
        raise DataError(f"Empty {name} response")
    if name == "funding":
        merged = _merge_funding(old, incoming, now, warn)
    else:
        window = _window(name, old, incoming, now.date())
        if name == "etf_flows":
            full_coverage(name, old, incoming, window | set(sorted(old)[-10:]))
        elif name == "stablecoins":
            full_coverage(name, old, incoming, window)
        if name == "stablecoins":
            for row in incoming.values():
                circulation(row)
            merged = _merge_stable(root, old, incoming, now, warn).values()
        else:
            merged = _merge_daily(name, old, incoming, window, warn).values()
    merged = sorted(merged, key=lambda row: row[key])
    if merged != previous:
        write_series(root, name, merged, key)
    return merged
