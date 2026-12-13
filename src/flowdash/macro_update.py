"""Bounded Yahoo refresh and independent health metadata."""
import logging
import re
import time

from . import macro_config as config
from .macro_store import backup_macro, empty_macro, merge_ticker, read_macro, write_macro
from .model import DataError, iso_utc
from .sources import yahoo_chart
from .store import read_json, write_json
from .update import SOURCE_FAILURES, STATUS_PATH

LOG = logging.getLogger(__name__)
TRANSPORT_ERRORS = ("HTTP timeout", "HTTP connection error")
CERT_ERROR = "HTTPS certificate verification failed"


def _safe_error(exc):
    # Never forward arbitrary provider descriptions or exception arguments.
    message = str(exc)
    if message in (*TRANSPORT_ERRORS, CERT_ERROR) or re.fullmatch(r"HTTP [1-5][0-9]{2}", message):
        return message
    if isinstance(exc, DataError) and re.fullmatch(r"macro_[a-z_]+", message):
        return message
    return "Invalid Yahoo response"


def record_macro_status(root, **fields):
    try:
        path = root / STATUS_PATH
        status = read_json(path, {})
        macro = status.setdefault("macro_credit", {})
        if any(macro.get(k) != v for k, v in fields.items()):
            macro.update(fields)
            write_json(path, status)
    except Exception as exc:
        LOG.warning("Macro status unavailable (%s)", type(exc).__name__)


def run_macro_update(root, client, clock, *, monotonic=time.monotonic):
    started = monotonic()
    notices = []
    changed = backup = False
    try:
        doc = read_macro(root)
    except DataError:
        backup_macro(root, clock(), corrupt=True)
        doc = empty_macro()
        changed = True
        notices.append({"code": "macro_cache_reset"})
    snapshots = doc["tickers"]
    previous = read_json(root / STATUS_PATH, {}).get("macro_credit", {})
    tickers = {}
    failed, skipped = [], []
    summary = {"disabled": False, "error": None, "last_attempt_utc": iso_utc(clock()),
               "last_success_utc": previous.get("last_success_utc"), "rate_limited": False,
               "budget_exhausted": False, "failed_tickers": failed, "skipped_tickers": skipped,
               "tickers": tickers, "notices": notices}
    consecutive = 0
    stop = None
    for index, ticker in enumerate(config.TICKERS):
        last_success = previous.get("tickers", {}).get(ticker, {}).get("last_success_utc")
        entry = {"last_success_utc": last_success, "error": None, "warnings": []}
        tickers[ticker] = entry

        def warn(code, **details):
            entry["warnings"].append({"code": code, **details})

        if not stop:
            if index:
                client.sleep(config.PACING_SECONDS)
            if monotonic() - started >= config.TIME_BUDGET_SECONDS:
                summary["budget_exhausted"] = True
                stop = "macro_budget_exhausted"
        if stop:
            skipped.append(ticker)
            entry["error"] = stop
            continue
        try:
            payload = yahoo_chart.fetch(client, ticker)
            now = clock()
            incoming = yahoo_chart.parse(payload, ticker, now, warn)
            old = snapshots.get(ticker)
            snapshot, revised = merge_ticker(old, incoming, warn)
        except SOURCE_FAILURES as exc:
            error = _safe_error(exc)
            entry["error"] = error
            failed.append(ticker)
            LOG.warning("Macro %s failed (%s)", ticker, type(exc).__name__)
            consecutive = consecutive + 1 if error in TRANSPORT_ERRORS else 0
            if error == "HTTP 429":
                summary["rate_limited"] = True
                stop = "macro_rate_limited"
            elif error == CERT_ERROR or consecutive >= config.CONSECUTIVE_TRANSPORT_FAILURES:
                stop = "macro_transport_failure"
        else:
            consecutive = 0
            changed |= snapshot is not old
            backup |= revised
            snapshots[ticker] = snapshot
            summary["last_success_utc"] = entry["last_success_utc"] = iso_utc(now)
    if backup:
        backup_macro(root, clock())
    if changed:
        write_macro(root, doc)
    record_macro_status(root, **summary)
    return summary
