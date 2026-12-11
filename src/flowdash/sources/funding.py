from datetime import UTC, datetime

from ..model import FUNDING_INTERVALS, HOUR, DataError, decimal, iso_utc

HOUR_MS = 3_600_000


def parse(points, source, warn):
    aligned = {}
    for timestamp, raw_rate in points:
        hour, offset = divmod(timestamp + HOUR_MS // 2, HOUR_MS)
        if abs(offset - HOUR_MS // 2) > 60_000:
            warn("funding_timestamp_anomaly", timestamp_ms=timestamp, provider=source)
            continue
        rate = decimal(raw_rate)
        if hour in aligned and aligned[hour] != rate:
            raise DataError("Conflicting funding settlements at the same hour")
        aligned[hour] = rate

    rows = []
    previous_hour = None
    for hour in sorted(aligned):
        interval = hour - previous_hour if previous_hour is not None else None
        previous_hour = hour
        if interval is not None and interval not in FUNDING_INTERVALS:
            warn("funding_interval_anomaly", hour=hour, provider=source)
            interval = None
        rows.append({
            "funding_time_utc": iso_utc(datetime(1970, 1, 1, tzinfo=UTC) + hour * HOUR),
            "interval_h": interval, "rate": float(aligned[hour]), "source": source,
        })
    return rows
