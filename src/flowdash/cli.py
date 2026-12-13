import argparse
import logging
import os
from pathlib import Path

from .build import run_build
from .http import HttpClient
from .lock import LockBusy, operation_lock
from .model import iso_utc
from .store import read_json, write_json
from .update import STATUS_PATH, run_update, utc_now

ROOT = Path(__file__).resolve().parents[2]
LOG = logging.getLogger(__name__)


def _positive_days(value):
    days = int(value)
    if days < 1:
        raise argparse.ArgumentTypeError("--days must be at least 1")
    return days


def _record_build_status(root, now, error=None):
    path = root / STATUS_PATH
    status = read_json(path, {})
    if error or status.get("build_error"):
        status["build_error"] = {"time_utc": iso_utc(now), "message": error} if error else None
        write_json(path, status)


def _run_macro(root, clock, client=None):
    # Protect the crypto result even if importing a macro module or recording
    # the failure itself fails. Both operations run under the existing lock.
    building = client is None
    try:
        from .macro_update import record_macro_status, run_macro_update

        if os.environ.get("FLOWDASH_MACRO", "on").strip().lower() == "off":
            record_macro_status(root, disabled=True)
            if building:
                from .macro_build import mark_macro_stale

                mark_macro_stale(root, clock(), disabled=True)
            return
        try:
            if building:
                from .macro_build import run_macro_build

                run_macro_build(root, clock())
                record_macro_status(root, disabled=False, build_error=None)
            else:
                run_macro_update(root, client, clock)
        except Exception as exc:
            action = "build" if building else "update"
            message = f"{type(exc).__name__} during macro {action}"
            LOG.warning("%s", message)
            if building:
                now = clock()
                record_macro_status(root, disabled=False, build_error={"time_utc": iso_utc(now), "message": message})
                from .macro_build import mark_macro_stale

                mark_macro_stale(root, now)
            else:
                record_macro_status(root, disabled=False, error=message, last_attempt_utc=iso_utc(clock()))
    except Exception as exc:
        LOG.warning("Macro unavailable (%s)", type(exc).__name__)


def main(argv=None, *, root=ROOT, clock=utc_now, client_factory=HttpClient):
    parser = argparse.ArgumentParser(prog="flowdash")
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill", help="Fetch and store source history")
    backfill.add_argument("--days", type=_positive_days, default=130)
    commands.add_parser("update", help="Fetch and merge the latest source observations")
    commands.add_parser("build", help="Build the static dashboard using local files")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        with operation_lock(root / "logs/flowdash.lock"):
            if args.command == "build":
                now = clock()
                try:
                    run_build(root, now)
                except (ValueError, OSError, TypeError, KeyError) as exc:
                    _record_build_status(root, now, f"{type(exc).__name__} while building dashboard")
                    raise
                else:
                    _record_build_status(root, now)
                    LOG.info("Wrote site/data/dashboard.json")
                    return 0
                finally:
                    _run_macro(root, lambda: now)
            with client_factory() as client:
                rc = run_update(root, client, getattr(args, "days", None), clock)
                _run_macro(root, clock, client)
                return rc
    except (LockBusy, ValueError, OSError, TypeError, KeyError) as exc:
        LOG.error("%s", exc)
        return 1
