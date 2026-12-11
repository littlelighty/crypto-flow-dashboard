from datetime import UTC, datetime

from ..model import DataError, iso_utc, midnight

URL = "https://api.alternative.me/fng/"
LIMIT = 130


def parse(payload, now):
    if payload["metadata"]["error"]:
        raise DataError("Alternative.me returned an API error")
    rows = []
    for row in payload["data"]:
        timestamp = datetime.fromtimestamp(int(row["timestamp"]), UTC)
        day = timestamp.date()
        value = int(row["value"])
        classification = row["value_classification"]
        if (timestamp != midnight(day) or timestamp > now or not 0 <= value <= 100
                or not isinstance(classification, str) or not classification.strip()):
            raise DataError("Invalid Alternative.me observation")
        rows.append({
            "date": str(day), "status": "final", "value": value,
            "classification": classification, "fetched_utc": iso_utc(now),
        })
    return rows
