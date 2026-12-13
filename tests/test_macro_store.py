from copy import deepcopy
from unittest.mock import Mock

import pytest

from flowdash.macro_store import MACRO_PATH, backup_macro, merge_ticker, read_macro, write_macro
from flowdash.model import DataError
from flowdash.sources.yahoo_chart import parse
from macro_fixture import NOW, chart


@pytest.fixture
def pair():
    old = parse(chart(), "ARCC", NOW, Mock())
    return old, deepcopy(old), Mock()


def test_unchanged(pair, tmp_path):
    old, new, warn = pair
    new["fetched_utc"] = "later"
    snapshot, backup = merge_ticker(old, new, warn)
    assert snapshot is old and not backup
    doc = {"schema_version": 1, "tickers": {"ARCC": snapshot}}
    write_macro(tmp_path, doc)
    assert read_macro(tmp_path) == doc


def test_uniform_rebase_never_splices(pair):
    old, new, warn = pair
    old["rows"].pop()
    for row in new["rows"]:
        row["adjclose"] *= .97
    result, backup = merge_ticker(old, new, warn)
    assert result is new and not backup
    warn.assert_called_once_with("macro_adj_rebased", factor=.97)
    assert result["rows"][-1]["adjclose"] / result["rows"][-2]["adjclose"] == pytest.approx(1, abs=.001)


def test_revision_backup(pair, tmp_path):
    old, new, warn = pair
    new["rows"][60]["adjclose"] *= 1.03
    assert merge_ticker(old, new, warn) == (new, True)
    warn.assert_called_once_with("macro_history_revised")
    write_macro(tmp_path, {"schema_version": 1, "tickers": {"ARCC": old}})
    backup_macro(tmp_path, NOW)
    path = tmp_path / MACRO_PATH
    assert next(path.parent.glob("snapshots/*/*.json")).read_bytes() == path.read_bytes()


@pytest.mark.parametrize("case", ["hole", "downgrade", "older", "short"])
def test_reject_regressions(pair, case):
    old, new, warn = pair
    if case == "hole":
        new["rows"].pop(5)
    elif case == "downgrade":
        new["rows"][-1]["status"] = "partial"
    elif case == "older":
        new["rows"].pop()
    else:
        new["rows"] = new["rows"][:199]
    with pytest.raises(DataError):
        merge_ticker(old, new, warn)


def test_rolling_and_partial_upgrade(pair):
    old, new, warn = pair
    old["rows"][-1].update(status="partial", adjclose=42)
    new["rows"].pop(0)
    assert merge_ticker(old, new, warn) == (new, False)
    warn.assert_not_called()


def test_missing_warning(pair):
    _, new, warn = pair
    del new["rows"][5:20]
    assert merge_ticker(None, new, warn) == (new, False)
    assert warn.call_args.args == ("macro_missing_bars",)
    assert len(warn.call_args.kwargs["dates"]) == 10
