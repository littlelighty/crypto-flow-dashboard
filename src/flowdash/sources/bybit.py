from ..model import DataError
from .binance import SYMBOL, millis

PRICE_URL = "https://api.bybit.com/v5/market/kline"
FUNDING_URL = "https://api.bybit.com/v5/market/funding/history"
MARKET = {"category": "linear", "symbol": SYMBOL}


def result(payload):
    if payload["retCode"] != 0:
        raise DataError(f"Bybit API error {int(payload['retCode'])}")
    response = payload["result"]
    if response["category"] != "linear" or response.get("symbol", SYMBOL) != SYMBOL:
        raise DataError("Unexpected Bybit market")
    return response


def fetch_klines(client, days):
    limit = min(days, 200)
    params = {**MARKET, "interval": "D", "limit": limit}
    observations = result(client.json(PRICE_URL, params))["list"]
    while observations and len(observations) < days and len(observations) % limit == 0:
        client.sleep(0.5)
        params = {**params, "end": min(int(row[0]) for row in observations) - 1}
        page = result(client.json(PRICE_URL, params))["list"]
        if not page:
            break
        if max(int(row[0]) for row in page) > params["end"]:
            raise DataError("Bybit candle pagination did not advance")
        observations.extend(page)
    return observations


def funding_points(payload):
    for row in payload:
        if row["symbol"] != SYMBOL:
            raise DataError("Unexpected Bybit funding symbol")
        yield int(row["fundingRateTimestamp"]), row["fundingRate"]


def fetch_funding(client, start, now):
    limit = 200
    params = {**MARKET, "limit": limit, "endTime": millis(now)}
    start_time = millis(start)
    previous_oldest = millis(now) + 1
    seen_cursors = set()
    while True:
        page = result(client.json(FUNDING_URL, params))
        points = list(funding_points(page["list"]))
        if not points:
            return
        oldest = min(timestamp for timestamp, _ in points)
        if oldest >= previous_oldest or max(timestamp for timestamp, _ in points) >= previous_oldest:
            raise DataError("Bybit funding pagination did not advance")
        yield from ((timestamp, rate) for timestamp, rate in points if timestamp >= start_time)
        if oldest <= start_time:
            return
        cursor = page.get("nextPageCursor")
        if cursor and cursor not in seen_cursors:
            seen_cursors.add(cursor)
            params = {**params, "cursor": cursor}
        elif len(points) >= limit or cursor:
            params = {**MARKET, "limit": limit, "endTime": oldest - 1}
        else:
            return
        previous_oldest = oldest
        client.sleep(0.5)
