from pathlib import Path
from shutil import which
from subprocess import run

import pytest
from bs4 import BeautifulSoup

SITE = Path(__file__).resolve().parents[1] / "site"
NODE = which("node")


@pytest.fixture
def run_app_js():
    if NODE is None:
        pytest.skip("Node.js is needed to run JavaScript regressions")

    def evaluate(checks):
        # Use an in-memory DOM and a fake fetch. The dashboard is never requested.
        setup = """
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const elements = new Map();
function makeElement(tag) {
  return {
    tag, children: [], dataset: {}, textContent: '',
    setAttribute() {}, addEventListener() {},
    replaceChildren(...children) { this.children = children; this.textContent = ''; },
  };
}
const document = {
  documentElement: { dataset: {} }, createElement: makeElement,
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, makeElement('div'));
    return elements.get(id);
  },
};
const context = vm.createContext({
  assert, document, URL, window: { innerWidth: 1024 },
  getComputedStyle: () => ({ fontFamily: 'sans-serif' }),
  fetch: () => new Promise(() => {}),
});
vm.runInContext(fs.readFileSync('app.js', 'utf8'), context, { filename: 'app.js' });
vm.runInContext(process.argv[1], context);
"""
        result = run([NODE, "-e", setup, checks], cwd=SITE, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr

    return evaluate


def test_static_assets_apply_theme_before_styles_and_use_self_only():
    html = (SITE / "index.html").read_text()
    soup = BeautifulSoup(html, "html.parser")
    theme = soup.select_one('head script[src="theme-init.js"]')
    css = soup.select_one('head link[rel="stylesheet"]')
    assert theme is not None and not (theme.has_attr("defer") or theme.has_attr("async"))
    assert html.index('src="theme-init.js"') < html.index('href="styles.css"')
    assert css["href"] == "styles.css"
    assert soup.select_one("button#theme-toggle") is not None
    csp = soup.select_one('meta[http-equiv="Content-Security-Policy"]')["content"]
    for clause in ("default-src 'self'", "script-src 'self'", "style-src 'self'",
                   "img-src 'self' data:", "connect-src 'self'", "object-src 'none'"):
        assert clause in csp
    assert "unsafe-inline" not in csp
    assert not soup.select("[style], style, script:not([src])")
    assert not any(attr.startswith("on") for tag in soup.find_all(True) for attr in tag.attrs)
    scripts = [script["src"] for script in soup.select("script")]
    assert scripts == ["theme-init.js", "vendor/echarts.min.js", "app.js"]
    for name in ("theme-init.js", "app.js"):
        source = (SITE / name).read_text()
        for method in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", ".style", "cssText"):
            assert method not in source


def test_crypto_charts_have_always_visible_directions_and_optional_explanations():
    soup = BeautifulSoup((SITE / "index.html").read_text(), "html.parser")
    for chart_id, phrase in {
        "chart-etf": "淨流入",
        "chart-stable": "流通量減少",
        "chart-fng": "更樂觀",
        "chart-funding": "看漲方付給看跌方",
    }.items():
        chart = soup.select_one(f"#dashboard #{chart_id}")
        guide = chart.find_previous_sibling(class_="chart-guide")
        assert guide.find_parent("details") is None
        text = guide.get_text()
        assert all(part in text for part in ("往上", "往下", phrase))
    details = soup.select("#dashboard .channel-help")
    assert len(details) >= 4
    assert all(item.name == "details" and item.summary for item in details)
    channel_help = soup.select_one(".channel-card details").get_text()
    assert "通道分歧" in channel_help
    assert "5 億美元（0.5 十億美元）" in channel_help
    assert "資料尚未更新" in soup.select_one(".footer .chart-guide").get_text()


def test_etf_daily_bars_have_static_legend_color_and_negative_datum_style(run_app_js):
    run_app_js("""
// Synthetic test data.
const color = { usdt: '#009979', blue: '#394beb', negative: '#d45567' };
const data = { series: { btc_price: [], etf_flows: [
  { date: '2026-12-09', daily_usd_m: 12, status: 'final' },
  { date: '2026-12-10', daily_usd_m: -10, status: 'final' },
  { date: '2026-12-11', daily_usd_m: null, status: 'pending' },
] } };
const [bars, rolling] = etfOptions(data, color).series;
assert.equal(bars.color, color.usdt);
assert.equal(bars.itemStyle.color, color.usdt);
assert.notEqual(bars.color, rolling.itemStyle.color);
assert.deepEqual(bars.data, [12, { value: -10, itemStyle: { color: color.negative } }, null]);
""")


def test_crypto_summary_and_charts_render_plain_language(run_app_js):
    run_app_js(r"""
// Synthetic test data.
const date = '2026-12-10';
const etf = { date, status: 'final', daily_usd_m: 12, rolling_30d_usd_b: 1.25, trading_days: 21, missing_dates: [] };
const stable = {
  date, status: 'final', anomaly: [], missing_30d_dates: {},
  daily_usd_m: { fiat: 50, usdt: 25, usdc: 20, others: 5 },
  rolling_30d_usd_b: { fiat: 0.50, total: 0.75, others: 0.25 },
};
const fng = { date, value: 20, mean_30d: 35, classification: 'Extreme Fear' };
const funding = { date, status: 'final', source: 'binance', apr: 0.08, avg_apr_7d: 0.04, valid_days_7d: 7 };
const data = {
  kpis: {
    etf_flows: etf, stablecoins: stable, fng, funding,
    dual_channel: { state: 'inflow', label: '雙通道淨流入', etf: {}, stablecoins: {} },
  },
  series: { etf_flows: [etf], stablecoins: [stable], fng: [fng], funding: [funding], btc_price: [] },
};
renderSummary(data);
assert.equal(byId('kpi-etf-day').textContent, '+12.0 百萬美元');
assert.equal(byId('kpi-etf-30d').textContent, '+1.25 十億美元');
assert.equal(byId('kpi-fiat-day').textContent, '+50.0 百萬美元');
assert.equal(byId('kpi-stable-30d').textContent, '+0.75 十億美元');
assert.equal(byId('kpi-fng-label').textContent, '極度恐懼');
assert.equal(byId('kpi-apr').textContent, '+8.00%');
const caption = byId('apr-chart-caption');
assert.equal(caption.hidden, false);
assert.equal(caption.textContent, '最新完整日 2026-12-10（UTC） · 近 7 日平均 +4.00%');

const tooltip = option => option.tooltip.formatter([{dataIndex: 0}]);
for (const [options, names, daily, rolling] of [
  [etfOptions, ['每日淨流量', '近 30 日累計'], '+12.0', '+1.25'],
  [stableOptions, ['USDT', 'USDC', '其他穩定幣', '近 30 日總變化'], '+25.0', '+0.75'],
]) {
  const option = options(data, {});
  assert.deepEqual(option.yAxis.map(axis => axis.name), ['百萬美元', '十億美元']);
  assert.deepEqual(option.series.map(series => series.name), names);
  assert(tooltip(option).includes(daily + ' 百萬美元'));
  assert(tooltip(option).includes(rolling + ' 十億美元'));
}
assert.equal(fngOptions(data, {}).series[0].name, '恐懼貪婪指數');
const apr = fundingOptions(data, {});
assert.equal(apr.yAxis.name, '年化費率');
assert.deepEqual(apr.series.map(series => series.name), ['日費率換算成年率', '近 7 日平均']);
assert.match(tooltip(apr), /日費率換算成年率  \+8\.00%/);
assert.match(tooltip(apr), /近 7 日平均  \+4\.00% · 7 個有效日/);

renderSummary({...data, kpis: {...data.kpis, funding: null}});
assert.equal(byId('kpi-apr').textContent, '—');
assert.equal(caption.textContent, '');
assert.equal(caption.hidden, true);
""")


def test_malformed_source_link_renders_as_text_and_other_sources_render(run_app_js):
    run_app_js("""
renderStatus({
  range: { start: '2026-09-13', end: '2026-12-11' }, errors: [], badges: {}, notices: [], methodology: [],
  sources: [
    { label: 'Malformed', url: 'https://[' },
    { label: 'Insecure', url: 'http://farside.co.uk' },
    { label: 'Unlisted', url: 'https://example.invalid' },
    { label: 'Farside', url: 'https://farside.co.uk/' },
  ],
});
const [malformed, insecure, unlisted, valid] = byId('sources').children;
for (const [item, label] of [[malformed, 'Malformed'], [insecure, 'Insecure'], [unlisted, 'Unlisted']]) {
  assert.equal(item.textContent, label);
  assert.equal(item.children.length, 0);
}
assert.equal(valid.children[0].href, 'https://farside.co.uk/');
assert.equal(valid.children[0].textContent, 'Farside');
""")


def test_etf_provisional_display(run_app_js):
    run_app_js("""
// Synthetic test data.
window.innerWidth = 390;
const row = { date: '2026-12-14', status: 'partial', daily_usd_m: null,
  provisional_total_usd_m: -12, missing_funds: ['ARKB', 'BTC'], missing_dates: [],
  rolling_30d_usd_b: 1.25, rolling_30d_includes_provisional: true };
const data = {series: {etf_flows: [row], btc_price: [], stablecoins: []},
  kpis: {etf_flows: row, dual_channel: {etf: {}, stablecoins: {}}}};
renderSummary(data);
assert.equal(byId('kpi-etf-day').textContent, '-12.0 百萬美元');
assert.equal(byId('etf-daily-note').textContent, '暫定・缺 ARKB、BTC');
assert.equal(byId('etf-window-note').textContent, '含暫定值');
assert.ok(byId('etf-chart-note').textContent.includes('暫定・缺 ARKB、BTC'));
const option = etfOptions(data, {});
const bar = option.series[0].data[0];
assert.equal(bar.value, -12);
assert.ok(bar.itemStyle.opacity < 1);
const tip = option.tooltip.formatter([{dataIndex: 0}]);
for (const text of ['暫定・缺 ARKB、BTC', '含暫定值', '-12.0 百萬美元']) assert.ok(tip.includes(text));
""")


def test_etf_zero_pending_and_long_fund_list(run_app_js):
    run_app_js(r"""
// Synthetic test data.
const row = {date: '2026-12-14', status: 'partial', provisional_total_usd_m: 0,
  missing_funds: [], missing_dates: []};
const data = {series: {etf_flows: [row], btc_price: [], stablecoins: []},
  kpis: {etf_flows: row, dual_channel: {etf: {}, stablecoins: {}}}};
renderSummary(data);
assert.equal(byId('kpi-etf-day').textContent, '+0.0 百萬美元');
assert.equal(byId('etf-daily-note').textContent, '暫定・待定稿');
row.missing_funds = ['A','B','C','D','<b>&'];
renderSummary(data);
const note = byId('etf-daily-note');
assert.equal(note.textContent, '暫定・缺 A、B、C、D、<b>&');
assert.equal(note.children.length, 0);
assert.equal(note.innerHTML, undefined);
const option = etfOptions(data, {});
assert.equal(option.series[0].data[0].value, 0);
assert.equal(option.tooltip.renderMode, 'richText');
assert.ok(option.tooltip.formatter([{dataIndex: 0}]).includes('D、\n<b>&'));
""")
