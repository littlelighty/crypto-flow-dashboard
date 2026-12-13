from datetime import date
from decimal import Decimal as D

import pytest

from flowdash import macro_compute as mc
from flowdash.macro_config import PAIRS, TICKERS
from flowdash.macro_store import final_closes
from macro_fixture import DAYS, NOW

END = NOW.date()
POINTS = mc.window_points(END, 30)


def series():
    # Synthetic test data.
    return {t: dict.fromkeys(DAYS, D(100)) for t in TICKERS}


def ratios(values):
    return {k: mc.ratio_closes(values[a], values[b]) for k, (a, b) in PAIRS.items()}


def test_calendar_base():
    assert POINTS[0] == date(2026, 11, 11)
    assert mc.base_trading_day(date(2026, 12, 28), 30) == date(2026, 11, 27)


@pytest.mark.parametrize("missing", [[0], [-1], [1, 2, 3]])
def test_coverage_independent_of_chart(missing):
    data = series()["BIZD"]
    for i in missing:
        del data[POINTS[i]]
    assert mc.window_return(data, POINTS) is None
    assert mc.drawdown_from_high(data, POINTS) == (None, None)
    chart = mc.rebased(data, POINTS)
    assert chart.count(None) == (len(POINTS) if 0 in missing else len(missing))


def test_dividends_do_not_create_drawdown():
    # Synthetic test data.
    rows = [{"date": str(day), "close": 150 - 4 * (i // 60), "adjclose": 134, "status": "final"}
            for i, day in enumerate(DAYS)]
    points = mc.window_points(END, 130)
    assert mc.drawdown_from_high(final_closes({"rows": rows}), points)[0] == 0
    assert mc.drawdown_from_high({d: D(r["close"]) for d, r in zip(DAYS, rows)}, points)[0] < D("-.026")


def test_drawdown():
    data = series()["BIZD"]
    data[POINTS[4]] = D(125)
    assert mc.drawdown_from_high(data, POINTS) == (D("-.2"), POINTS[4])
    data[END] = D(130)
    assert mc.drawdown_from_high(data, POINTS) == (0, END)


def test_ratio_excess_and_basket():
    data = series()
    data["HYG"][END], data["IEI"][END] = D(110), D(125)
    del data["IEI"][POINTS[2]]
    data["ARCC"][END], data["SPY"][END] = D(108), D(105)
    r = ratios(data)
    assert mc.rebased(r["HYG_IEI"], POINTS)[2] is None
    values, _ = mc.signal_values(data, r, END)
    assert values["hyg_iei_30d"] == D("1.10") / D("1.25") - 1
    assert values["basket_excess_30d"] == D("-.03")
    del data["OWL"][END]
    assert mc.signal_values(data, r, END)[0]["basket_excess_30d"] is None
    assert mc.common_dates(data, END)[-1] == END
    del data["XLF"][END]
    assert mc.common_dates(data, END)[-1] == DAYS[-2]


def test_boundaries():
    assert [mc.signal_level(D(v), D("-.05"), D("-.10")) for v in
            ("-.05", "-.0499999999", "-.0500000001", "-.10")] == [1, 0, 1, 2]


@pytest.mark.parametrize("levels,state", [
    ([2, 2, 0, 0], "stress"), ([2, 0, 0, 0], "watch"), ([1, 1, 0, 0], "watch"),
    ([1, 0, 0, None], "calm"), ([2, 2, None, None], "unavailable"),
])
def test_states(levels, state):
    assert mc.stress_state(levels) == state


def test_hysteresis():
    args = ([D("-.031"), None, D("-.025"), D("-.024"), D("-.023"), D("-.012"), D("-.011")],
            D("-.015"), D("-.03"))
    assert list(mc.hysteresis_levels(*args)) == [2, None, 2, 2, 1, 1, 0]
    assert list(mc.hysteresis_levels(*args, ratio=1)) == [2, None, 1, 1, 1, 0, 0]


def test_replay():
    data = series()
    result = mc.replay(data, ratios(data), DAYS)
    assert result == mc.replay(data, ratios(data), DAYS)
    assert result[-2:] == (None, None)
    assert all(row["state"] == "calm" for row in result[3])
    data["HYG"][END] = D(95)
    assert mc.replay(data, ratios(data), DAYS)[-2:] == ("calm", str(END))


def test_freshness():
    assert mc.macro_freshness(END, NOW, False) == "fresh"
    assert mc.macro_freshness(END, NOW, True) == "delayed"
    assert mc.macro_freshness(DAYS[-2], NOW, False) == "delayed"
    assert mc.macro_freshness(DAYS[-3], NOW, False) == "stale"
