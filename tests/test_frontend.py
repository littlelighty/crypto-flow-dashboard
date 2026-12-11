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
    scripts = [script["src"] for script in soup.select("script")]
    assert scripts == ["theme-init.js", "vendor/echarts.min.js", "app.js"]
    for name in ("theme-init.js", "app.js"):
        source = (SITE / name).read_text()
        for method in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert method not in source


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
