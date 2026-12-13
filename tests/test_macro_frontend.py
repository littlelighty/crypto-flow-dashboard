import json
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from shutil import which
from subprocess import run
from unittest.mock import Mock

import pytest
from bs4 import BeautifulSoup

from flowdash.macro_build import make_macro
from flowdash.macro_config import TICKERS
from flowdash.model import ET, iso_utc
from flowdash.sources.yahoo_chart import parse
from macro_fixture import NOW, chart

SITE = Path(__file__).resolve().parents[1] / "site"


def test_macro_independent_section():
    soup = BeautifulSoup((SITE / "index.html").read_text(), "html.parser")
    assert soup.select_one("main > section#macro")
    assert not soup.select("#dashboard #macro, #macro script, #macro [style]")
    assert len(soup.select("#macro .range-toggle button")) == 3
    assert soup.select_one("#macro .table-wrap[tabindex='0']")


def run_app(checks, payload=None, *, missing=None, now=NOW):
    if not which("node"):
        pytest.skip("Node.js needed for JavaScript regressions")
    setup = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {data, missing, now} = JSON.parse(fs.readFileSync(0, 'utf8'));
const requests = [];
const elements = new Map();
const observed = [];
const charts = {};
function makeElement(tag) {
  return { tag, dataset: {}, hidden: true, children: [], classList: {toggle(){}},
    addEventListener(event, fn) { this[event] = fn; },
    setAttribute(key, value) { this[key] = value; },
    replaceChildren(...nodes) { this.children = nodes; },
    append(node) { this.children.push(node); },
  };
}
function get(id) {
  if (missing && id.startsWith(missing)) return null;
  if (!elements.has(id)) elements.set(id, {...makeElement('div'), id});
  return elements.get(id);
}
vm.runInNewContext(fs.readFileSync('app.js', 'utf8'), {
  document: { documentElement: makeElement('html'), getElementById: get, createElement: makeElement },
  Date: class extends Date { static now() {return Date.parse(now);} },
  URL, window: {innerWidth: 375}, getComputedStyle: () => ({getPropertyValue: () => '#555'}),
  fetch: async url => {
    requests.push(url);
    return {ok: url.endsWith('macro_credit.json'), json: async () => data};
  },
  ResizeObserver: class {observe(node) {observed.push(node.id)}},
  echarts: {init: target => ({setOption(option) {charts[target.id] = option;}, dispose(){}})},
});
"""
    script = setup + "setImmediate(() => {\n" + checks + "\n});"
    inputs = {"data": payload, "missing": missing, "now": now.isoformat()}
    result = run(["node", "-e", script], cwd=SITE, capture_output=True, text=True,
                 input=json.dumps(inputs), timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="module")
def macro_payload():
    doc = {"tickers": {t: parse(chart(t), t, NOW, Mock()) for t in TICKERS}}
    return make_macro(doc, {}, NOW)


def test_cached_html_without_macro():
    run_app("assert.deepEqual(requests, ['data/dashboard.json']);", missing="macro")


def test_missing_macro_button(macro_payload):
    run_app("""
  assert.equal(requests[0], 'data/dashboard.json');
  assert.equal(get('macro-body').hidden, false);
  get('macro-window-30').click();
  assert.equal(get('macro-window-30')['aria-pressed'], 'true');
""", macro_payload, missing="macro-window-90")


STALE_CHECKS = """
  assert.equal(get('macro-freshness').textContent, '過期');
  assert.equal(get('macro-freshness').dataset.state, 'stale');
  assert.equal(get('macro-stress').dataset.stress, 'stale');
  assert.equal(get('macro-stress').textContent, '資料過期');
  assert(get('macro-stress-meta').textContent.includes(data.stress.computed_label));
  assert.equal(get('macro-body').hidden, false);
"""
FRESH_CHECKS = "assert.equal(get('macro-freshness').textContent, '正常');"


def test_macro_expiry_over_weekend(macro_payload):
    boundary = NOW + timedelta(hours=36)
    run_app(FRESH_CHECKS, macro_payload, now=boundary)
    run_app(STALE_CHECKS, macro_payload, now=boundary + timedelta(seconds=1))


def test_recent_build_with_lagging_expected_date(macro_payload):
    # Friday is one completed session behind on Monday, two at Tuesday's gate.
    gate = datetime(2026, 12, 15, 18, tzinfo=ET)
    payload = {**macro_payload, "generated_utc": iso_utc(gate - timedelta(hours=1))}
    run_app(FRESH_CHECKS, payload, now=gate - timedelta(seconds=1))
    run_app(STALE_CHECKS, payload, now=gate)


def test_expected_date_lag_excludes_thanksgiving():
    now = datetime(2026, 11, 25, 19, tzinfo=ET)
    doc = {"tickers": {t: parse(chart(t), t, NOW, Mock()) for t in TICKERS}}
    payload = make_macro(doc, {}, now)
    friday = now.replace(day=27)
    payload["generated_utc"] = iso_utc(friday)
    run_app(FRESH_CHECKS, payload, now=friday)


def test_crypto_404_macro_still_interactive(macro_payload):
    payload = deepcopy(macro_payload)
    payload["tickers"][0]["error"] = "<script>bad()</script>"
    for url in ["http://finance.yahoo.com", "https://example.com", "https://["]:
        payload["sources"].append({"url": url, "label": "<script>"})
    run_app(r"""
  assert.equal(get('dashboard').hidden, true);
  assert.equal(get('page-message').hidden, false);
  assert.equal(get('macro-body').hidden, false);
  assert.equal(get('macro-stress').dataset.stress, data.stress.state);
  assert.equal(get('macro-stress').dataset.direction, undefined);
  assert.equal(observed.length, 2);
  const overview = charts['chart-macro-rebased'];
  assert.equal(overview.series.length, 9);
  assert.equal(overview.legend.type, 'scroll');
  assert.equal(Object.values(overview.legend.selected).filter(v => !v).length, 4);
  assert(overview.series.every(s => s.connectNulls === false));
  const ratios = charts['chart-macro-ratios'];
  assert.equal(ratios.yAxis.length, 2);
  assert.equal(ratios.series[1].yAxisIndex, 1);
  assert.equal(ratios.series[1].name, 'HYG/IEI');
  assert(ratios.yAxis.every(a => a.scale));
  for (const axis of ratios.yAxis) {
    assert.equal(axis.min({min: 105}), 100);
    assert.equal(axis.max({max: 95}), 100);
    assert.equal(axis.min({min: 95}), 95);
    assert.equal(axis.max({max: 105}), 105);
  }
  assert.equal(ratios.tooltip.renderMode, 'richText');
  assert(ratios.tooltip.formatter([{dataIndex:0}]).startsWith(data.windows['90'].base_date));
  const links = get('macro-sources').children;
  assert.equal(links[0].children[0].href, 'https://finance.yahoo.com/');
  assert(links.slice(1).every(item => item.children.length === 0));
  assert(get('macro-table-body').children[0].children[2].children[0].textContent.includes('<script>'));
  get('macro-window-30').click();
  assert.equal(get('macro-window-30')['aria-pressed'], 'true');
  assert.equal(get('macro-window-90')['aria-pressed'], 'false');
  assert(get('macro-table-caption').textContent.includes('30D'));
  assert.equal(charts['chart-macro-ratios'].series[0].data.length, data.windows['30'].dates.length);
  get('theme-toggle').click();
  assert.equal(get('theme-toggle')['aria-pressed'], 'true');
""", payload)
