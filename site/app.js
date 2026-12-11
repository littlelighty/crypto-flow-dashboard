"use strict";

const byId = (id) => document.getElementById(id);
const show = (id, value) => { byId(id).textContent = value; };
const present = (value) => value !== null && value !== undefined;
const locale = "zh-TW";
const timeLabel = new Intl.DateTimeFormat(locale, {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Taipei",
});
const formats = {
  millions: new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "always" }),
  billions: new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always" }),
  percent: new Intl.NumberFormat(locale, { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always" }),
  price: new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  mean: new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }),
};
const classifications = {
  "Extreme Fear": "極度恐懼", Fear: "恐懼", Neutral: "中性", Greed: "貪婪", "Extreme Greed": "極度貪婪",
};
const statusText = {
  final: "已定稿", incomplete: "結算間隔未滿 24h 或來源不一致", pending: "更新中（尚未公布）",
  partial: "更新中（部分公布）", provisional: "暫定", missing: "缺資料", closed: "NYSE 休市",
  calendar_unavailable: "日曆未涵蓋",
};
const freshnessLabels = { fresh: "正常", delayed: "延遲", stale: "過期", unknown: "未知" };
const chartIds = ["chart-etf", "chart-stable", "chart-fng", "chart-funding"];
const charts = new Map();
let dashboard;
let resizeObserver;

function provider(source, price = false) {
  if (source === "binance") return price ? "Binance 現貨" : "Binance";
  if (source === "bybit") return price ? "Bybit 永續" : "Bybit";
  return "—";
}

function formatted(value, type) {
  if (!present(value)) return "—";
  const suffix = { millions: " US$m", billions: " US$B", price: " USDT" }[type] || "";
  return formats[type].format(value) + suffix;
}

function signed(id, value, type) {
  show(id, formatted(value, type));
  const el = byId(id);
  if (present(value) && value !== 0) {
    el.dataset.sign = value > 0 ? "positive" : "negative";
  } else {
    delete el.dataset.sign;
  }
}

function taipei(value) {
  return value ? timeLabel.format(new Date(value)) : "無成功紀錄";
}

function element(tag, text, className) {
  const el = document.createElement(tag);
  if (present(text)) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function interval(channel, suffix) {
  if (!channel.end) return "—";
  return `${channel.start} 至 ${channel.end} · ${suffix}`;
}

function renderSummary(data) {
  const { etf_flows: etf, stablecoins: stable, fng, btc_price: btc, funding, dual_channel: dual } = data.kpis;
  for (const id of ["kpi-direction", "channel-direction"]) {
    show(id, dual.label);
    byId(id).dataset.direction = dual.state;
  }
  signed("kpi-etf-30d", etf?.rolling_30d_usd_b, "billions");
  signed("kpi-etf-day", etf?.daily_usd_m, "millions");
  if (etf) show("kpi-etf-date", etf.date);
  signed("kpi-fiat-30d", stable?.rolling_30d_usd_b.fiat, "billions");
  signed("kpi-fiat-day", stable?.daily_usd_m.fiat, "millions");
  if (stable) show("kpi-fiat-date", stable.date);
  signed("kpi-stable-30d", stable?.rolling_30d_usd_b.total, "billions");
  show("kpi-others-30d", formatted(stable?.rolling_30d_usd_b.others, "billions"));
  show("kpi-fng", present(fng?.value) ? `${fng.value} / 100` : "—");
  show("kpi-fng-label", fng ? (Object.hasOwn(classifications, fng.classification)
    ? classifications[fng.classification] : fng.classification) : "—");
  show("kpi-fng-mean", formatted(fng?.mean_30d, "mean"));
  show("kpi-btc", formatted(btc?.close, "price"));
  show("kpi-btc-source", btc ? `${provider(btc.source, true)} · ${btc.date} · ${statusText[btc.status]}` : "—");
  signed("kpi-apr", funding?.apr, "percent");
  if (funding) {
    show("apr-chart-caption", `UTC 日 · 最新完整日 ${funding.date} · 7D 均值 ${formatted(funding.avg_apr_7d, "percent")}`);
  }
  signed("channel-etf", dual.etf.value_usd_b, "billions");
  signed("channel-stable", dual.stablecoins.value_usd_b, "billions");
  show("channel-etf-window", interval(dual.etf,
    present(dual.etf.trading_days) ? `${dual.etf.trading_days} 個交易日 · 美東` : "美東"));
  show("channel-stable-window", interval(dual.stablecoins, "UTC"));

  const etfPending = data.series.etf_flows.filter((point) => ["pending", "partial"].includes(point.status)).at(-1);
  const etfMissing = etf?.missing_dates.length ? `30D 資料不完整，缺 ${etf.missing_dates.join("、")}` : "";
  const stableLatest = data.series.stablecoins.filter((point) => point.status !== "missing").at(-1);
  const anomaly = data.series.stablecoins.filter((point) => point.anomaly.length).at(-1);
  chartNote("etf-chart-note", [etfPending && `${etfPending.date} ${statusText[etfPending.status]}`, etfMissing]);
  chartNote("stable-chart-note", [
    stableLatest?.status === "provisional" && `${stableLatest.date} 為暫定資料`,
    anomaly && `最近一次異常變動 ${anomaly.date}`,
  ]);
}

function chartNote(id, notes) {
  const content = notes.filter(Boolean).join("。");
  show(id, content);
  byId(id).hidden = !content;
}

function renderStatus(data) {
  show("last-updated", data.last_updated_utc ? taipei(data.last_updated_utc) : "—");
  byId("last-updated").dateTime = data.last_updated_utc || "";
  show("data-range", `${data.range.start} 至 ${data.range.end}`);
  const failures = data.errors.map((error) => element(
    "li", `${error.label} · ${error.message} · 上次成功 ${taipei(error.last_success_utc)}`,
  ));
  byId("errors").replaceChildren(...failures);
  byId("error-banner").hidden = failures.length === 0;
  byId("badges").replaceChildren(...Object.values(data.badges).map((badge) => {
    const item = element("li", badge.label);
    const state = element("span", freshnessLabels[badge.state] || "未知", "badge-state");
    state.dataset.state = badge.state;
    item.append(state);
    if (badge.failed) item.append(element("span", `上次成功 ${taipei(badge.last_success_utc)}`, "badge-detail"));
    return item;
  }));
  byId("notices").replaceChildren(...data.notices.map((notice) => element("li", `${notice.label}（${notice.count}）`)));
  byId("notices").hidden = data.notices.length === 0;
  byId("sources").replaceChildren(...data.sources.map((source) => {
    const item = element("li", source.label);
    let url;
    try {
      url = new URL(source.url);
    } catch {
      return item;
    }
    if (url.protocol !== "https:" || !["farside.co.uk", "stablecoins.llama.fi", "api.alternative.me",
      "api.binance.com", "fapi.binance.com", "api.bybit.com"].includes(url.hostname)) {
      return item;
    }
    const link = element("a", source.label);
    link.href = url.href;
    item.replaceChildren(link);
    return item;
  }));
  byId("methodology").replaceChildren(...data.methodology.flatMap(({ label, text }) => [
    element("dt", label), element("dd", text),
  ]));
}

function palette() {
  const css = getComputedStyle(document.documentElement);
  return Object.fromEntries([
    "text", "muted", "grid", "surface", "line", "accent", "positive", "negative", "blue", "violet",
    "usdt", "usdc", "others", "amber", "band-low", "band-mid-low", "band-neutral", "band-mid-high", "band-high",
  ].map((name) => [name, css.getPropertyValue(`--${name}`).trim()]));
}

function shortDate(value) {
  return value.slice(5).replace("-", "/");
}

function axis(name, color, options = {}) {
  const { prefix = "", suffix = "", ...rest } = options;
  return {
    type: "value", name, nameGap: 12, nameTextStyle: { color: color.muted, fontSize: 10 },
    splitNumber: 4, splitLine: { lineStyle: { color: color.grid } },
    axisLabel: { color: color.muted, fontSize: 10, hideOverlap: true,
      formatter: (value) => `${prefix}${new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(value)}${suffix}` },
    ...rest,
  };
}

function rightAxis(name, color, options = {}) {
  return axis(name, color, { position: "right", splitLine: { show: false }, ...options });
}

function plotLine(name, data, color, extra = {}) {
  return {
    name, type: "line", data, itemStyle: { color }, lineStyle: { color, width: 2 },
    showSymbol: false, connectNulls: false, ...extra,
  };
}

function plotBar(name, data, color, extra = {}) {
  return { name, type: "bar", data, itemStyle: { color }, barMaxWidth: 12, ...extra };
}

function commonOptions(rows, color, formatTooltip, plot = {}) {
  return {
    animation: false,
    backgroundColor: "transparent",
    textStyle: { color: color.text, fontFamily: getComputedStyle(document.documentElement).fontFamily },
    legend: { bottom: 2, itemWidth: 11, itemHeight: 7, itemGap: 10, textStyle: { color: color.muted, fontSize: 10 } },
    grid: { top: 29, left: 44, right: 19, bottom: 47, ...plot },
    xAxis: {
      type: "category", data: rows.map((row) => row.date), axisTick: { show: false },
      axisLine: { lineStyle: { color: color.grid } },
      axisLabel: { color: color.muted, fontSize: 10, hideOverlap: true,
        interval: Math.max(0, Math.floor(rows.length / (window.innerWidth < 700 ? 4 : 6)) - 1), formatter: shortDate },
    },
    tooltip: {
      trigger: "axis", renderMode: "richText", confine: true, padding: 10,
      backgroundColor: color.surface, borderColor: color.line, borderWidth: 1,
      textStyle: { color: color.text, fontSize: 11 },
      axisPointer: { type: "line", lineStyle: { color: color.muted, type: "dashed" } },
      formatter: (points) => {
        const row = rows[points[0]?.dataIndex];
        return row ? [row.date, ...formatTooltip(row, points[0].dataIndex)].join("\n") : "";
      },
    },
  };
}

function etfOptions(data, color) {
  const rows = data.series.etf_flows;
  const prices = data.series.btc_price;
  const overlay = byId("btc-overlay").checked;
  const unsettled = rows.filter((row) => ["partial", "pending"].includes(row.status)).at(-1);
  const pendingMarker = unsettled ? {
    silent: true, symbol: "none", data: [{ xAxis: unsettled.date }],
    lineStyle: { color: color.amber, type: "dashed", opacity: 0.5 },
    label: { formatter: "更新中", position: "insideEndTop", color: color.amber, fontSize: 10 },
  } : undefined;
  const flows = rows.map(({ daily_usd_m: value }) =>
    value < 0 ? { value, itemStyle: { color: color.negative } } : value);
  const series = [
    plotBar("ETF 日淨流", flows, color.usdt, {
      color: color.usdt,
      markLine: pendingMarker,
    }),
    plotLine("ETF 30D", rows.map((row) => row.rolling_30d_usd_b), color.blue, { yAxisIndex: 1 }),
  ];
  const axes = [axis("US$m", color), rightAxis("US$B", color)];
  if (overlay) {
    axes.push(rightAxis("USDT", color, { offset: 42, scale: true }));
    series.push(plotLine("BTC 價格", prices.map((row) => row.close), color.violet, {
      yAxisIndex: 2, lineStyle: { color: color.violet, width: 1.5, type: "dashed" },
    }));
  }
  return {
    ...commonOptions(rows, color, (row, index) => {
      const notes = [`日淨流量  ${formatted(row.daily_usd_m, "millions")} · ${statusText[row.status]}`,
        `30D  ${formatted(row.rolling_30d_usd_b, "billions")} · ${row.trading_days ?? "—"} 個交易日`];
      if (row.missing_dates.length) {
        for (let offset = 0; offset < row.missing_dates.length; offset += 3) {
          notes.push(`缺 ${row.missing_dates.slice(offset, offset + 3).map(shortDate).join("、")}`);
        }
      }
      if (overlay) {
        const price = prices[index];
        notes.push(`BTC  ${formatted(price.close, "price")} · ${provider(price.source, true)} · ${statusText[price.status]}`);
      }
      return notes;
    }, { right: overlay ? 88 : 45 }),
    yAxis: axes, series,
  };
}

function stableOptions(data, color) {
  const rows = data.series.stablecoins;
  const series = [
    plotBar("USDT", rows.map((row) => row.daily_usd_m.usdt), color.usdt, { stack: "daily" }),
    plotBar("USDC", rows.map((row) => row.daily_usd_m.usdc), color.usdc, { stack: "daily" }),
    plotBar("Others", rows.map((row) => row.daily_usd_m.others), color.others, {
      stack: "daily",
      itemStyle: { color: color.others, decal: { symbol: "rect", color: color.surface,
        dashArrayX: [1, 0], dashArrayY: [2, 4], rotation: Math.PI / 4 } },
    }),
    plotLine("Total 30D", rows.map((row) => row.rolling_30d_usd_b.total), color.blue, { yAxisIndex: 1 }),
  ];
  return {
    ...commonOptions(rows, color, (row) => {
      const notes = [statusText[row.status], `USDT  ${formatted(row.daily_usd_m.usdt, "millions")}`,
        `USDC  ${formatted(row.daily_usd_m.usdc, "millions")}`,
        `Others  ${formatted(row.daily_usd_m.others, "millions")}`,
        `Total 30D  ${formatted(row.rolling_30d_usd_b.total, "billions")}`];
      const absent = row.missing_30d_dates.total;
      if (absent?.length) notes.push(`30D 缺 ${shortDate(absent[0])}（共 ${absent.length} 日）`);
      if (row.anomaly.length) notes.push("流通量變動超過異常門檻");
      return notes;
    }, { right: 46 }),
    yAxis: [axis("US$m", color), rightAxis("US$B", color)], series,
  };
}

function fngOptions(data, color) {
  const rows = data.series.fng;
  const bands = [[0, 25, "band-low"], [25, 45, "band-mid-low"], [45, 55, "band-neutral"],
    [55, 75, "band-mid-high"], [75, 100, "band-high"]];
  return {
    ...commonOptions(rows, color, (row) => [
      present(row.value) ? `指數  ${row.value} / 100` : "缺資料",
      `30D 均值  ${formatted(row.mean_30d, "mean")}`,
    ]),
    yAxis: axis("指數", color, { min: 0, max: 100, interval: 25 }),
    series: [plotLine("恐懼貪婪指數", rows.map((row) => row.value), color.accent, {
      markArea: { silent: true, data: bands.map(([min, max, key]) => [
        { yAxis: min, itemStyle: { color: color[key] } }, { yAxis: max },
      ]) },
    })],
  };
}

function fundingOptions(data, color) {
  const rows = data.series.funding;
  return {
    ...commonOptions(rows, color, (row) => [
      `APR  ${formatted(row.apr, "percent")} · ${statusText[row.status]}`,
      `7D 平均  ${formatted(row.avg_apr_7d, "percent")} · ${row.valid_days_7d} 個有效日`,
      `來源  ${provider(row.source)}`,
    ]),
    yAxis: axis("APR %", color, { suffix: "%" }),
    series: [
      plotLine("日費率 APR", rows.map((row) => present(row.apr) ? row.apr * 100 : null), color.accent),
      plotLine("7D 平均", rows.map((row) => present(row.avg_apr_7d) ? row.avg_apr_7d * 100 : null), color.violet),
    ],
  };
}

function createCharts() {
  const theme = document.documentElement.dataset.theme === "dark" ? "dark" : undefined;
  const color = palette();
  const options = [etfOptions, stableOptions, fngOptions, fundingOptions];
  chartIds.forEach((id, index) => {
    const target = byId(id);
    charts.get(id)?.dispose();
    const chart = echarts.init(target, theme, { renderer: "canvas" });
    chart.setOption(options[index](dashboard, color));
    charts.set(id, chart);
  });
}

function syncThemeControl() {
  const dark = document.documentElement.dataset.theme === "dark";
  byId("theme-toggle").setAttribute("aria-pressed", String(dark));
  byId("theme-toggle").setAttribute("aria-label", dark ? "切換淺色主題" : "切換深色主題");
  show("theme-label", dark ? "淺色" : "深色");
}

function displayMessage(message, error = false) {
  byId("page-message").hidden = false;
  byId("page-message").classList.toggle("error", error);
  show("page-message", message);
}

byId("theme-toggle").addEventListener("click", () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  try {
    localStorage.setItem("theme", root.dataset.theme);
  } catch {
    // Theme changes remain available in the current page.
  }
  syncThemeControl();
  if (charts.size) createCharts();
});

byId("btc-overlay").addEventListener("change", () => {
  charts.get("chart-etf")?.setOption(etfOptions(dashboard, palette()), { notMerge: true });
});

async function loadDashboard() {
  syncThemeControl();
  try {
    const response = await fetch("data/dashboard.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    dashboard = await response.json();
    if (dashboard.schema_version !== 1) throw new Error("Unknown dashboard schema");
    renderStatus(dashboard);
    renderSummary(dashboard);
    byId("dashboard").hidden = false;
    byId("page-message").hidden = true;
    if (!dashboard.data_available) displayMessage("目前沒有市場資料。請先執行回補或每日更新，再重新載入此頁。");
    if (typeof echarts === "undefined") {
      displayMessage("市場摘要已載入。圖表元件目前無法載入，請確認本機 ECharts 檔案。", true);
      return;
    }
    createCharts();
    resizeObserver = new ResizeObserver((entries) => {
      for (const { target } of entries) charts.get(target.id)?.resize();
    });
    chartIds.forEach((id) => resizeObserver.observe(byId(id)));
  } catch {
    displayMessage("目前無法讀取儀表板資料。請確認已產生 dashboard.json，並透過本機預覽伺服器開啟此頁。", true);
  }
}

loadDashboard();
