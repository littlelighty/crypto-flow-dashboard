"""Private, atomic 1y snapshots. Never splice different adjustment bases."""
import hashlib
from datetime import UTC, date
from statistics import median

from . import macro_config as config
from .calendar import is_trading_day
from .model import DataError, dates, decimal
from .store import atomic_write, read_json, write_json

MACRO_PATH = "data/macro_raw/macro_credit.json"


def empty_macro():
    return {"schema_version": 1, "tickers": {}}


def read_macro(root):
    try:
        doc = read_json(root / MACRO_PATH, empty_macro())
        _validate_macro(doc)
    except DataError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        # Malformed JSON, missing fields and invalid dates are recoverable.
        # I/O failures must propagate without resetting the cache.
        raise DataError("Malformed macro cache") from exc
    return doc


def _validate_macro(doc):
    if doc["schema_version"] != 1 or not isinstance(doc["tickers"], dict):
        raise DataError("Unsupported macro schema")
    for ticker, entry in doc["tickers"].items():
        if (ticker not in config.TICKERS or not isinstance(entry["rows"], list)
                or not entry["rows"] or not entry["fetched_utc"]):
            raise DataError("Invalid macro snapshot")
        previous = None
        for row in entry["rows"]:
            day = date.fromisoformat(row["date"])
            if (not is_trading_day(day) or (previous and day <= previous)
                    or row["status"] not in ("final", "partial")
                    or min(decimal(row["close"]), decimal(row["adjclose"])) <= 0):
                raise DataError("Invalid cached macro bar")
            previous = day
        if not any(row["status"] == "final" for row in entry["rows"]):
            raise DataError("No final macro bars")


def final_closes(entry):
    return {date.fromisoformat(row["date"]): decimal(row["adjclose"])
            for row in entry["rows"] if row["status"] == "final"}


def merge_ticker(old, new, warn):
    incoming = final_closes(new)
    if len(incoming) < config.MIN_BARS:
        raise DataError("macro_short_snapshot")
    first, last = min(incoming), max(incoming)
    expected = [d for d in dates(first, last) if is_trading_day(d)]
    missing = [str(d) for d in expected if d not in incoming]
    if len(missing) > len(expected) * config.MISSING_BAR_WARN_RATIO:
        warn("macro_missing_bars", count=len(missing), dates=missing[:10])
    if not old:
        return new, False

    before = final_closes(old)
    if last < max(before):
        raise DataError("macro_stale_response")
    if any(d >= first and d not in incoming for d in before):
        raise DataError("macro_lost_final")
    if old == {**new, "fetched_utc": old["fetched_utc"]}:
        return old, False

    factors = [incoming[d] / before[d] for d in before.keys() & incoming.keys()]
    if factors:
        factor = median(factors)
        if any(abs(f / factor - 1) > config.UNIFORM_FACTOR_TOL for f in factors):
            warn("macro_history_revised")
            return new, True
        if abs(factor - 1) > config.UNIFORM_FACTOR_TOL:
            warn("macro_adj_rebased", factor=float(factor))
    return new, False


def backup_macro(root, now, *, corrupt=False):
    path = root / MACRO_PATH
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()[:16]
    name = f"corrupt-{digest}.json" if corrupt else f"{digest}.json"
    target = path.parent / "snapshots" / str(now.astimezone(UTC).date()) / name
    if not target.exists():
        atomic_write(target, content)


def write_macro(root, document):
    write_json(root / MACRO_PATH, document)
