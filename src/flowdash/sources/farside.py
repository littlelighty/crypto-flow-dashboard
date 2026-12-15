import re
from datetime import date
from decimal import Decimal

from bs4 import BeautifulSoup

from ..calendar import calendar_known, expected_etf_date, is_trading_day
from ..model import DataError, ET, decimal, etf_gate, iso_utc

URL = "https://farside.co.uk/bitcoin-etf-flow-all-data/"
DATE_PATTERN = re.compile(r"^\d{1,2}\s+[A-Za-z]{3}\s+\d{4}$")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SUMMARIES = {"total", "average", "maximum", "minimum"}


def cells(row):
    return [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]


def amount(value):
    if value == "-":
        return None
    value = value.replace(",", "")
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    return decimal(value)


def provisional_fields(funds):
    values = [decimal(value) for value in funds.values() if value is not None]
    return {
        "provisional_total_usd_m": float(sum(values)) if values else None,
        "missing_funds": sorted(name for name, value in funds.items() if value is None),
    }


def active_funds(rows):
    """Yield published rows in date order, ignoring pre-launch and stopped funds."""
    previous = set()
    for row in sorted(rows, key=lambda item: item["date"]):
        funds = row.get("by_fund", {})
        reported = {name for name, value in funds.items() if value is not None}
        if not reported:
            continue
        yield row, {name: value for name, value in funds.items()
                    if value is not None or name in previous}
        previous = reported


def parse(html, now, warn):
    table = BeautifulSoup(html, "html.parser").select_one("table.etf")
    if table is None:
        raise DataError("Farside ETF table missing")
    rows = [cells(row) for row in table.find_all("tr")]
    header_index = next(
        (index for index, row in enumerate(rows) if {"Date", "Total"} <= set(row)), None
    )
    if header_index is None:
        raise DataError("Farside Date/Total headers missing")
    header = rows[header_index]
    if len(set(header)) != len(header) or len(header) < 3:
        raise DataError("Farside duplicate headers or missing fund columns")
    date_index = header.index("Date")

    parsed = []
    for row in rows[header_index + 1:]:
        if not row:
            continue
        label = row[date_index] if date_index < len(row) else row[0]
        if not DATE_PATTERN.fullmatch(label):
            if label.casefold() not in SUMMARIES:
                warn("unknown_row", label=label[:60])
            continue
        if len(row) != len(header):
            raise DataError("Farside date row width does not match its header")
        day, month, year = label.split()
        day = date(int(year), MONTHS.index(month.casefold()) + 1, int(day))
        raw = dict(zip(header, row))
        total = amount(raw.pop("Total"))
        del raw["Date"]
        funds = {name: amount(value) for name, value in raw.items()}
        values = [value for value in funds.values() if value is not None]
        if day > now.astimezone(ET).date():
            raise DataError(f"Future Farside date {day}")
        if calendar_known(day) and not is_trading_day(day):
            if values or total not in (None, 0):
                raise DataError(f"Farside published values on NYSE closure {day}")
            warn("closure_placeholder", date=str(day))
            continue

        diff = None
        if not values:
            status = "pending"
            if total not in (None, 0):
                warn("sum_check_failed", date=str(day), total_usd_m=float(total))
        else:
            status = "final" if now >= etf_gate(day) and total is not None else "partial"
            if total is not None:
                diff = total - sum(values)
                tolerance = max(Decimal("0.2"), Decimal("0.05") * (len(values) + 1))
                if abs(diff) > tolerance:
                    if None in funds.values():
                        status = "partial"
                    warn("sum_check_failed", date=str(day), difference_usd_m=float(diff))
        parsed.append({
            "date": str(day),
            "status": status,
            "total_usd_m": float(total) if status == "final" else None,
            "by_fund": {name: None if value is None else float(value) for name, value in funds.items()},
            "sum_check_diff": None if diff is None else float(diff),
            "fetched_utc": iso_utc(now),
        })
    # A pending placeholder does not end the latest session's settlement grace.
    latest = max((r["date"] for r in parsed if r["status"] != "pending"), default=None)
    expected = expected_etf_date(now)
    for row, active in active_funds(parsed):
        settling = row["date"] == latest and (expected is None or row["date"] >= str(expected))
        if row["status"] == "partial" or (settling and None in active.values()):
            row.update(status="partial", total_usd_m=None, **provisional_fields(active))
    return parsed
