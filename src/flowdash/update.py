import logging
from collections import Counter
from datetime import UTC, datetime

from .compute import stable_series
from .model import DAY, FUNDING_WINDOW, DataError, iso_utc, midnight
from .sources import binance, bybit, defillama_stables as stable, farside, fng, funding
from .store import SERIES, read_json, upsert, write_json
from .validate import limited_coverage

LOG = logging.getLogger(__name__)
STATUS_PATH = "site/data/status.json"
BAD_RESPONSE = (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError)
SOURCE_FAILURES = (*BAD_RESPONSE, OSError)


def utc_now():
    return datetime.now(UTC)


def _provider_error(exc):
    if isinstance(exc, DataError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Local or network I/O failure ({exc.strerror or type(exc).__name__})"
    return f"Invalid response or data shape ({type(exc).__name__})"


def _with_fallback(fetch, warn):
    try:
        return fetch(binance, "binance")
    except BAD_RESPONSE as exc:
        primary = _provider_error(exc)
        warn("provider_fallback", previous_source="binance", provider="bybit", reason=primary)
    try:
        return fetch(bybit, "bybit")
    except BAD_RESPONSE as exc:
        raise DataError(f"Binance: {primary}; Bybit: {_provider_error(exc)}") from exc


def _price(client, clock, days, warn):
    limit = days or 4

    def fetch(module, provider):
        payload = module.fetch_klines(client, limit)
        now = clock()
        rows = [binance.parse_kline(row, now, provider) for row in payload]
        limited_coverage(rows, now.date(), limit - 1)
        return rows, now

    return _with_fallback(fetch, warn)


def _funding(client, clock, days, warn):
    now = clock().astimezone(UTC)
    cutoff = now - FUNDING_WINDOW
    first_day = cutoff.date()
    if days is None:
        # A provider switch requires a whole UTC day inside the overwrite window.
        if midnight(first_day) < cutoff:
            first_day += DAY
    else:
        first_day = min(first_day, now.date() - (days - 1) * DAY)
    # Fetch one extra UTC day to measure the first retained settlement interval.
    start = midnight(first_day - DAY)

    def fetch(module, provider):
        points = module.fetch_funding(client, start, now)
        rows = [row for row in funding.parse(points, provider, warn)
                if row["funding_time_utc"][:10] >= str(first_day)]
        limited_coverage(rows, now.date(), (now.date() - first_day).days, funding=True)
        return rows, now

    return _with_fallback(fetch, warn)


def _fetch(name, client, clock, days, warn):
    if name == "etf_flows":
        html = client.get(farside.URL).text
        now = clock()
        return farside.parse(html, now, warn), now
    if name == "stablecoins":
        total = client.json(stable.URLS[0])
        observed = clock()
        components = [client.json(url) for url in stable.URLS[1:]]
        return stable.parse([total, *components], observed), clock()
    if name == "fng":
        payload = client.json(fng.URL, {"limit": fng.LIMIT, "format": "json"})
        now = clock()
        rows = fng.parse(payload, now)
        limited_coverage(rows, now.date(), max(2, min(fng.LIMIT, days or 1) - 1))
        return rows, now
    if name == "btc_price":
        return _price(client, clock, days, warn)
    return _funding(client, clock, days, warn)


def run_update(root, client, days=None, clock=utc_now):
    path = root / STATUS_PATH
    status = read_json(path, {})
    sources = status.setdefault("sources", {})
    failed = []
    for name in SERIES:
        entry = sources.setdefault(name, {})
        warnings = []

        def warn(code, **details):
            warnings.append({"code": code, **details})

        try:
            rows, fetched_at = _fetch(name, client, clock, days, warn)
            merged = upsert(root, name, rows, fetched_at, warn)
            if name == "stablecoins":
                end = fetched_at.date()
                for row in stable_series(merged, end - 89 * DAY, end):
                    if row["anomaly"]:
                        warn("anomaly", date=row["date"], components=row["anomaly"])
        except SOURCE_FAILURES as exc:
            failed.append(name)
            entry["error"] = _provider_error(exc)
            LOG.error("%s: %s", name, entry["error"])
        else:
            entry["last_success_utc"] = iso_utc(fetched_at)
            entry["error"] = None
            LOG.info("%s: %s observations", name, len(merged))
        entry["warnings"] = warnings
        for code, count in Counter(item["code"] for item in warnings).items():
            if code == "closure_placeholder":
                LOG.info("%s: %s (%d)", name, code, count)
            else:
                LOG.warning("%s: %s (%d)", name, code, count)

    status["last_attempt_utc"] = iso_utc(clock())
    status["failed_sources"] = failed
    write_json(path, status)
    return int(bool(failed))
