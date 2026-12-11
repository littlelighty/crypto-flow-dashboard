from datetime import UTC, datetime

from ..model import DataError, decimal, iso_utc, midnight, utc_status

URL = "https://stablecoins.llama.fi/stablecoincharts/all"
URLS = (URL, f"{URL}?stablecoin=1", f"{URL}?stablecoin=2")
COLUMNS = ("total_circ_usd", "usdt_circ_usd", "usdc_circ_usd")


def parse_series(payload):
    series = {}
    for row in payload:
        timestamp = datetime.fromtimestamp(int(row["date"]), UTC)
        day = timestamp.date()
        if timestamp != midnight(day) or day in series:
            raise DataError("Invalid or duplicate DeFiLlama daily timestamp")
        peg = row["totalCirculatingUSD"].get("peggedUSD")
        value = None if peg is None else decimal(peg)
        if value is not None and value < 0:
            raise DataError(f"Negative DeFiLlama circulation on {day}")
        series[day] = value
    if not series or all(value is None for value in series.values()):
        raise DataError("Empty DeFiLlama circulation series")
    return series


def parse(payloads, now):
    series = [parse_series(payload) for payload in payloads]
    rows = []
    for day in sorted(set().union(*series)):
        if day > now.astimezone(UTC).date():
            raise DataError(f"Future DeFiLlama date {day}")
        total, usdt, usdc = values = [item.get(day) for item in series]
        if None not in values and total - usdt - usdc < 0:
            raise DataError(f"DeFiLlama Others < 0 on {day}")
        rows.append({
            "date": str(day), "status": utc_status(day, now), "fetched_utc": iso_utc(now),
            **{field: float(value) if value is not None else None for field, value in zip(COLUMNS, values)},
        })
    return rows
