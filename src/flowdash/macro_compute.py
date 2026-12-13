"""Pure calculations on final adjusted observations, with no forward filling."""

from . import macro_config as config
from .calendar import expected_equity_date, is_trading_day, previous_trading_day
from .model import DAY, dates


def base_trading_day(end, width):
    target = end - width * DAY
    return target if is_trading_day(target) else previous_trading_day(target)


def window_points(end, width):
    base = base_trading_day(end, width) if end else None
    return [d for d in dates(base, end) if is_trading_day(d)] if base else []


def common_dates(series, expected):
    if not expected:
        return []
    shared = set.intersection(*(set(series[t]) for t in config.CORE))
    return sorted(d for d in shared if d <= expected)


def macro_freshness(latest, now, failed):
    expected = expected_equity_date(now)
    if not expected:
        return "unknown"
    if latest and latest >= expected:
        return "delayed" if failed else "fresh"
    if latest and latest == previous_trading_day(expected):
        return "delayed"
    return "stale"


def ratio_closes(a, b):
    return {d: a[d] / b[d] for d in a.keys() & b.keys() if b[d] > 0}


def sufficient(values, points):
    return (bool(points) and values.get(points[0], 0) > 0 and points[-1] in values
            and sum(d in values for d in points) >= config.MIN_COVERAGE * len(points))


def window_return(values, points):
    if sufficient(values, points):
        return values[points[-1]] / values[points[0]] - 1


def drawdown_from_high(values, points):
    if not sufficient(values, points):
        return None, None
    high = max((d for d in points if d in values), key=values.get)
    return values[points[-1]] / values[high] - 1, high


def rebased(values, points):
    base = values.get(points[0]) if points else None
    return [100 * values[d] / base if base and base > 0 and d in values else None for d in points]


def excess(value, benchmark):
    if value is not None and benchmark is not None:
        return value - benchmark


def signal_values(series, ratios, end):
    short = window_points(end, 30)
    long = window_points(end, 130)
    members = [window_return(series[t], short) for t in config.BASKET]
    basket = None
    if None not in members:
        basket = excess(sum(members) / len(members), window_return(series["SPY"], short))
    drawdown, high = drawdown_from_high(series["BIZD"], long)
    metrics = {}
    for key, (a, b) in config.PAIRS.items():
        value = None
        if sufficient(ratios[key], short):
            # One division prevents intermediate rounding at exact thresholds.
            base = short[0]
            value = series[a][end] * series[b][base] / (series[b][end] * series[a][base]) - 1
        metrics[f"{key.lower()}_30d"] = value
    metrics.update(basket_excess_30d=basket, bizd_drawdown_130d=drawdown)
    return metrics, high


def signal_level(value, watch, stress):
    if value is not None:
        return 2 if value <= stress else 1 if value <= watch else 0


def hysteresis_levels(values, watch, stress, ratio=config.HYSTERESIS_RATIO):
    previous = 0
    for value in values:
        if value is None:
            yield None
            continue
        level = signal_level(value, watch, stress)
        if previous == 2 and value <= stress * ratio:
            level = 2
        elif previous >= 1 and value <= watch * ratio:
            level = max(1, level)
        previous = level
        yield level


def stress_state(levels):
    available = [level for level in levels if level is not None]
    if len(available) < config.MIN_SIGNALS:
        return "unavailable"
    if available.count(2) >= 2:
        return "stress"
    if 2 in available or available.count(1) >= 2:
        return "watch"
    return "calm"


def replay(series, ratios, common):
    # Warm up on the entire shared snapshot, then expose only the last 130D.
    observations = [signal_values(series, ratios, d) for d in common]
    levels = {}
    for key, (_, watch, stress) in config.STRESS_RULES.items():
        values = (metrics[key] for metrics, _ in observations)
        levels[key] = list(hysteresis_levels(values, watch, stress))
    history = []
    previous = changed = None
    for index, day in enumerate(common):
        if day < common[-1] - 130 * DAY:
            continue
        state = stress_state(column[index] for column in levels.values())
        if history and history[-1]["state"] != state:
            previous, changed = history[-1]["state"], str(day)
        history.append({"date": str(day), "state": state})
    metrics, high = observations[-1] if observations else (dict.fromkeys(config.STRESS_RULES), None)
    latest = {key: column[-1] if column else None for key, column in levels.items()}
    return metrics, high, latest, history, previous, changed
