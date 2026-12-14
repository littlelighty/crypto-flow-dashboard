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
    assert soup.html["lang"] == "zh-Hant-TW"
    assert soup.select_one("main > section#macro")
    assert not soup.select("#dashboard #macro, #macro script, #macro [style]")
    assert len(soup.select("#macro .range-toggle button")) == 3
    assert soup.select_one("#macro .table-wrap[tabindex='0']")


def test_macro_primer_and_ticker_glossary_are_available_without_hover():
    soup = BeautifulSoup((SITE / "index.html").read_text(), "html.parser")
    primer = soup.select_one("#macro .macro-primer")
    assert primer.h3.get_text(strip=True) == "30 秒看懂"
    assert primer.find_next_sibling(id="macro-body")
    glossary = primer.select_one("details#macro-glossary")
    assert "名詞小辭典" in glossary.summary.get_text()
    assert soup.select_one('#macro-plots a#macro-glossary-link[href="#macro-glossary"]')
    expected = {
        "SPY": ("美股 S&P 500 大盤", "比較基準"),
        "XLF": ("美國金融股 ETF", "摩根大通、美國銀行"),
        "BIZD": ("一籃子 BDC", "上市版私募信貸基金"),
        "ARCC": ("艾瑞斯資本", "最大的上市 BDC"),
        "ARES": ("艾瑞斯資產管理", "旗下子公司管理 ARCC"),
        "OWL": ("藍貓頭鷹資本", "主打私募信貸"),
        "APO": ("阿波羅全球管理", "私募股權與私募信貸"),
        "HYG": ("高收益（垃圾）公司債", "違約風險"),
        "IEI": ("3–7 年期美國公債", "幾乎沒有違約風險"),
    }
    assert set(expected) == set(TICKERS)
    entries = glossary.select("dt")
    assert len(entries) == len(expected)
    for entry in entries:
        label = entry.get_text()
        name, explanation = expected[label.split(" · ")[0]]
        assert name in label
        assert explanation in entry.find_next_sibling("dd").get_text()
    for phrase in ("信用市場健康度", "分母大漲", "個別產業", "其他訊號是否同時轉弱", "外部天氣預報"):
        assert phrase in glossary.get_text()
    assert "信用緊縮時，資金常先撤出最高風險的資產，幣圈也可能受影響。" in glossary.get_text()
    for panel in soup.select("#macro-plots .panel"):
        guide = panel.select_one(".chart-guide")
        assert guide.find_parent("details") is None
        assert "往上" in guide.get_text() and "往下" in guide.get_text()
    rules = soup.select_one(".macro-status details")
    for phrase in ("平穩", "留意", "承壓", "4 項訊號", "至少 2 項", "緩衝機制", "募資與管理費"):
        assert phrase in rules.get_text()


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
const frames = [];
let focused;
function makeElement(tag) {
  return { tag, dataset: {}, hidden: true, children: [], classList: {toggle(){}},
    addEventListener(event, fn) { this[event] = fn; },
    setAttribute(key, value) { this[key] = value; },
    replaceChildren(...nodes) { this.children = nodes; },
    append(node) { this.children.push(node); },
    querySelector(tag) { return this.children.find(child => child.tag === tag); },
    focus() { focused = this; },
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
  requestAnimationFrame: callback => frames.push(callback),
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


def test_macro_glossary_link_opens_and_focuses_summary(macro_payload):
    run_app("""
  const glossary = get('macro-glossary');
  const summary = makeElement('summary');
  glossary.open = false;
  glossary.append(summary);
  for (let clicks = 0; clicks < 2; clicks++) {
    focused = null;
    get('macro-glossary-link').click();
    assert.equal(glossary.open, true);
    frames.shift()();
    assert.equal(focused, summary);
  }
""", macro_payload)


STALE_CHECKS = """
  assert.equal(get('macro-freshness').textContent, '過期');
  assert.equal(get('macro-freshness').dataset.state, 'stale');
  assert.equal(get('macro-stress').dataset.stress, 'stale');
  assert.equal(get('macro-stress').textContent, '資料過期');
  assert(get('macro-stress-meta').textContent.includes(data.stress.computed_label));
  assert.match(get('macro-stress-reading').textContent, /資料已過期.*更新後再判讀/);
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


@pytest.mark.parametrize(("state", "levels", "freshness", "reading"), [
    ("calm", [0, 0, 0, 0], "fresh",
     "可用的 4 項訊號中，0 項承壓、0 項留意。目前未出現轉弱訊號，信用環境平穩。"),
    ("calm", [0, 1, 0, 0], "delayed",
     "可用的 4 項訊號中，0 項承壓、1 項留意。單一留意訊號尚未觸發整體警示。"),
    ("watch", [2, 0, 0, None], "fresh",
     "可用的 3 項訊號中，1 項承壓、0 項留意。已出現轉弱跡象，接下來可看其他訊號是否也走弱。"),
    ("stress", [2, 2, 1, 0], "delayed",
     "可用的 4 項訊號中，2 項承壓、1 項留意。多個訊號同時顯示壓力，企業借貸市場的風險升高。"),
    ("unavailable", [0, None, None, 2], "delayed",
     "目前只有 2 項訊號可用，至少需要 3 項才能判讀整體信用壓力。"),
    ("constructor", [0, 0, 0, 0], "fresh",
     "可用的 4 項訊號中，0 項承壓、0 項留意。目前無法判讀整體信用壓力。"),
])
def test_macro_reading_uses_current_signal_levels(macro_payload, state, levels, freshness, reading):
    # Synthetic variations of the test fixture exercise each existing payload state.
    payload = deepcopy(macro_payload)
    payload["freshness"]["state"] = freshness
    stress = payload["stress"]
    stress.update(state=state, available_signals=sum(level is not None for level in levels))
    for signal, level in zip(stress["signals"], levels, strict=True):
        signal.update(level=level, raw_level=0 if level == 2 else level, available=level is not None)
        if level is None:
            signal.update(value=None, reason="樣本不足或缺資料")
        elif signal["key"] == "basket_excess_30d":
            signal["value"] = -0.03
    if freshness == "delayed" and state != "unavailable":
        reading += "資料更新有延遲，這是根據最近可用資料的解讀。"
    run_app(f"""
  const text = get('macro-stress-reading').textContent;
  assert.equal(text, {json.dumps(reading, ensure_ascii=False)});
  const cards = get('macro-signals').children;
  assert.equal(cards.length, 4);
  const titleIds = new Set();
  for (const card of cards) {{
    const title = card.children[0];
    assert.equal(title.tag, 'h4');
    assert(title.id);
    assert.equal(card['aria-labelledby'], title.id);
    titleIds.add(title.id);
    assert.match(card.children.find(item => item.className === 'chart-guide').textContent, /往上.*往下/);
    assert.equal(card.children.at(-1).tag, 'details');
    assert.equal(card.children.at(-1).children[0].tag, 'summary');
  }}
  assert.equal(titleIds.size, 4);
  assert.match(cards[0].children[2].textContent, /BIZD／XLF.*影子銀行.*大銀行/);
  assert.match(cards[0].children[3].textContent, /往上.*跑贏大銀行.*往下.*落後/);
  assert.match(cards[1].children[2].textContent, /與股市無直接關係/);
  assert.match(cards[1].children[3].textContent, /違約.*信用利差/);
  assert.match(cards[2].children[3].textContent, /負值.*跑輸大盤.*雜訊較多.*搭配其他訊號/);
  assert.match(cards[3].children[2].textContent, /近 130 個日曆日高點（約 4 個多月）/);
  assert.equal(cards[2].children[1].children[0].textContent,
    data.stress.signals[2].available ? '-3.00 個百分點' : '—');
  for (const [index, signal] of data.stress.signals.entries()) {{
    const level = cards[index].children[1].children[1];
    if (signal.level === null) assert.equal(level.textContent, '資料不足');
    if (signal.level === 2) assert.equal(level.textContent, '承壓（緩衝中）');
    else assert(!level.textContent.includes('緩衝'));
  }}
""", payload)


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
  const tickerLabels = {
    SPY: '美股大盤', XLF: '美國金融股', BIZD: '私募信貸基金',
    ARCC: '艾瑞斯資本', ARES: '艾瑞斯資管', OWL: '藍貓頭鷹', APO: '阿波羅資管',
    HYG: '高收益公司債', IEI: '中期美國公債',
  };
  assert.equal(overview.tooltip.renderMode, 'richText');
  const labels = get('macro-table-body').children.map(row => row.children[0]);
  for (const [seriesIndex, { name }] of overview.series.entries()) {
    const entry = labels.find(label => label.textContent === name);
    const shortName = entry.children[0];
    assert.equal(shortName.className, 'ticker-name');
    assert.equal(shortName.textContent, tickerLabels[name]);
    const title = `${name} · ${tickerLabels[name]}`;
    assert.equal(overview.legend.formatter(name), title);
    assert(overview.tooltip.formatter([{dataIndex: 0, seriesIndex}]).includes(title));
  }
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
  assert.equal(ratios.legend.formatter('BIZD/XLF'), 'BIZD/XLF · 私募信貸對金融股');
  assert.equal(ratios.legend.formatter('HYG/IEI'), 'HYG/IEI · 高收益債對美債');
  const ratioTooltip = ratios.tooltip.formatter([{dataIndex: 0}, {dataIndex: 0, seriesIndex: 1}]);
  assert(ratioTooltip.startsWith(data.windows['90'].base_date));
  assert.match(ratioTooltip, /BIZD\/XLF · 私募信貸對金融股/);
  assert.match(ratioTooltip, /HYG\/IEI · 高收益債對美債/);
  const rebasedPlot = get('chart-macro-rebased');
  const ratioPlot = get('chart-macro-ratios');
  assert.match(rebasedPlot['aria-label'], /^九檔標的基準化走勢，回看 90 個日曆日，期初 100，期末/);
  assert.match(ratioPlot['aria-label'], /^兩組信用比值基準化走勢，回看 90 個日曆日，期初 100，期末/);
  const links = get('macro-sources').children;
  assert.equal(links[0].children[0].href, 'https://finance.yahoo.com/');
  assert(links.slice(1).every(item => item.children.length === 0));
  assert(get('macro-table-body').children[0].children[2].children[0].textContent.includes('<script>'));
  get('macro-window-30').click();
  assert.equal(get('macro-window-30')['aria-pressed'], 'true');
  assert.equal(get('macro-window-90')['aria-pressed'], 'false');
  assert(get('macro-table-caption').textContent.includes('30 個日曆日'));
  assert.equal(charts['chart-macro-ratios'].series[0].data.length, data.windows['30'].dates.length);
  assert.match(rebasedPlot['aria-label'], /^九檔標的基準化走勢，回看 30 個日曆日/);
  assert.match(ratioPlot['aria-label'], /^兩組信用比值基準化走勢，回看 30 個日曆日/);
  get('theme-toggle').click();
  assert.equal(get('theme-toggle')['aria-pressed'], 'true');
""", payload)
