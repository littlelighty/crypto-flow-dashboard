from datetime import UTC, datetime

from ..model import DAY, DataError, decimal, midnight, utc_status

PRICE_URL = "https://api.binance.com/api/v3/klines"
FUNDING_URL = "https://fapi.binance.com/fapi/v1/fundingRate"
SYMBOL = "BTCUSDT"


def millis(moment):
    return int(moment.timestamp() * 1000)


def parse_kline(row, now, source):
    timestamp = datetime.fromtimestamp(int(row[0]) / 1000, UTC)
    day = timestamp.date()
    opening, closing = decimal(row[1]), decimal(row[4])
    if timestamp != midnight(day) or timestamp > now or min(opening, closing) <= 0:
        raise DataError(f"Invalid {source} daily candle")
    status = utc_status(day, now)
    if source == "binance":
        close_time = datetime.fromtimestamp(int(row[6]) / 1000, UTC)
        if not timestamp <= close_time < midnight(day + DAY):
            raise DataError("Invalid Binance candle close timestamp")
        if now <= close_time:
            status = "provisional"
    return {
        "date": str(day), "status": status, "open": float(opening), "close": float(closing),
        "source": source,
    }


def fetch_klines(client, days):
    limit = min(days, 1000)
    params = {"symbol": SYMBOL, "interval": "1d", "limit": limit}
    observations = client.json(PRICE_URL, params)
    while observations and len(observations) < days and len(observations) % limit == 0:
        client.sleep(0.5)
        params = {**params, "endTime": min(int(row[0]) for row in observations) - 1}
        page = client.json(PRICE_URL, params)
        if not page:
            break
        if max(int(row[0]) for row in page) > params["endTime"]:
            raise DataError("Binance candle pagination did not advance")
        observations.extend(page)
    return observations


def funding_points(payload):
    for row in payload:
        if row["symbol"] != SYMBOL:
            raise DataError("Unexpected Binance funding symbol")
        yield int(row["fundingTime"]), row["fundingRate"]


def fetch_funding(client, start, now):
    end = millis(now)
    start_time = millis(start)
    limit = 500
    while start_time <= end:
        params = {"symbol": SYMBOL, "limit": limit, "startTime": start_time, "endTime": end}
        points = list(funding_points(client.json(FUNDING_URL, params)))
        if any(not start_time <= timestamp <= end for timestamp, _ in points):
            raise DataError("Binance funding pagination returned a timestamp outside the request")
        yield from points
        if len(points) < limit:
            return
        start_time = max(timestamp for timestamp, _ in points) + 1
        if start_time <= end:
            client.sleep(0.5)
