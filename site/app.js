"use strict";

const byId = (id) => document.getElementById(id);
const show = (id, value) => { byId(id).textContent = value; };
const present = (value) => value !== null && value !== undefined;
const locale = "zh-TW";
const timeLabel = new Intl.DateTimeFormat(locale, {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Taipei",
});
const signedTwoDecimals = new Intl.NumberFormat(locale, {
  minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always",
});
const formats = {
  millions: new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "always" }),
  billions: signedTwoDecimals,
  points: signedTwoDecimals,
  percent: new Intl.NumberFormat(locale, { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "always" }),
  price: new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  mean: new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }),
};
const classifications = {
  "Extreme Fear": "極度恐懼", Fear: "恐懼", Neutral: "中性", Greed: "貪婪", "Extreme Greed": "極度貪婪",
};
const statusText = {
  final: "已定稿", incomplete: "結算間隔未滿 24 小時或來源不一致", pending: "更新中（尚未公布）",
  partial: "更新中（部分公布）", provisional: "暫定", missing: "缺資料", closed: "美股休市",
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
  const suffix = { millions: " 百萬美元", billions: " 十億美元", price: " USDT", points: " 個百分點" }[type] || "";
  return formats[type].format(type === "points" ? value * 100 : value) + suffix;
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

function etfDaily(row) {
  return row?.status === "partial" ? row.provisional_total_usd_m : row?.daily_usd_m;
}

function etfLabel(row, wrap = false) {
  if (row.status !== "partial") return statusText[row.status];
  const funds = row.missing_funds || [];
  if (!funds.length) return "暫定・待定稿";
  const list = funds.map((name, i) => wrap && i && i % 4 === 0 ? "\n" + name : name);
  return "暫定・缺 " + list.join("、");
}

function renderSummary(data) {
  const { etf_flows: etf, stablecoins: stable, fng, btc_price: btc, funding, dual_channel: dual } = data.kpis;
  for (const id of ["kpi-direction", "channel-direction"]) {
    show(id, dual.label);
    byId(id).dataset.direction = dual.state;
  }
  signed("kpi-etf-30d", etf?.rolling_30d_usd_b, "billions");
  signed("kpi-etf-day", etfDaily(etf), "millions");
  chartNote("etf-daily-note", [etf?.status === "partial" && etfLabel(etf)]);
  chartNote("etf-window-note", [etf?.rolling_30d_includes_provisional && "含暫定值"]);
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
  chartNote("apr-chart-caption", [funding &&
    `最新完整日 ${funding.date}（UTC） · 近 7 日平均 ${formatted(funding.avg_apr_7d, "percent")}`]);
  signed("channel-etf", dual.etf.value_usd_b, "billions");
  signed("channel-stable", dual.stablecoins.value_usd_b, "billions");
  show("channel-etf-window", interval(dual.etf,
    present(dual.etf.trading_days) ? `${dual.etf.trading_days} 個交易日 · 美東` : "美東"));
  show("channel-stable-window", interval(dual.stablecoins, "UTC"));

  const etfRows = data.series.etf_flows;
  const etfPending = etfRows.filter((row) => row.status === "pending").at(-1);
  const partialNotes = etfRows.filter((row) => row.status === "partial").map((row) =>
    `${row.date} ${formatted(etfDaily(row), "millions")}（${etfLabel(row)}）`);
  const etfMissing = etf?.missing_dates.length ? `近 30 日資料不完整，缺 ${etf.missing_dates.join("、")}` : "";
  const stableLatest = data.series.stablecoins.filter((point) => point.status !== "missing").at(-1);
  const anomaly = data.series.stablecoins.filter((point) => point.anomaly.length).at(-1);
  chartNote("etf-chart-note", [...partialNotes,
    partialNotes.length && "淡色長條只計入已公布的基金",
    etfRows.some((row) => row.rolling_30d_includes_provisional) && "涵蓋暫定日的 30 日累計含暫定值",
    etfPending && `${etfPending.date} ${statusText[etfPending.status]}`, etfMissing]);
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
        return row ? [row.date, ...formatTooltip(row, points[0].dataIndex, points)].join("\n") : "";
      },
    },
  };
}

function etfOptions(data, color) {
  const rows = data.series.etf_flows;
  const prices = data.series.btc_price;
  const overlay = byId("btc-overlay").checked;
  const unsettled = rows.filter((row) => row.status === "pending").at(-1);
  const pendingMarker = unsettled ? {
    silent: true, symbol: "none", data: [{ xAxis: unsettled.date }],
    lineStyle: { color: color.amber, type: "dashed", opacity: 0.5 },
    label: { formatter: "更新中", position: "insideEndTop", color: color.amber, fontSize: 10 },
  } : undefined;
  const flows = rows.map((row) => {
    const value = etfDaily(row);
    if (row.status === "partial") {
      return { value, itemStyle: { color: value < 0 ? color.negative : color.usdt, opacity: 0.5 } };
    }
    return value < 0 ? { value, itemStyle: { color: color.negative } } : value;
  });
  const series = [
    plotBar("每日淨流量", flows, color.usdt, {
      color: color.usdt,
      markLine: pendingMarker,
    }),
    plotLine("近 30 日累計", rows.map((row) => row.rolling_30d_usd_b), color.blue, { yAxisIndex: 1 }),
  ];
  const axes = [axis("百萬美元", color), rightAxis("十億美元", color)];
  if (overlay) {
    axes.push(rightAxis("USDT", color, { offset: 42, scale: true }));
    series.push(plotLine("比特幣價格", prices.map((row) => row.close), color.violet, {
      yAxisIndex: 2, lineStyle: { color: color.violet, width: 1.5, type: "dashed" },
    }));
  }
  return {
    ...commonOptions(rows, color, (row, index) => {
      const notes = [`日淨流量  ${formatted(etfDaily(row), "millions")}\n${etfLabel(row, true)}`,
        `近 30 日累計  ${formatted(row.rolling_30d_usd_b, "billions")} · ${row.trading_days ?? "—"} 個交易日`];
      if (row.rolling_30d_includes_provisional) notes.push("含暫定值");
      if (row.missing_dates.length) {
        for (let offset = 0; offset < row.missing_dates.length; offset += 3) {
          notes.push(`缺 ${row.missing_dates.slice(offset, offset + 3).map(shortDate).join("、")}`);
        }
      }
      if (overlay) {
        const price = prices[index];
        notes.push(`比特幣  ${formatted(price.close, "price")} · ${provider(price.source, true)} · ${statusText[price.status]}`);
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
    plotBar("其他穩定幣", rows.map((row) => row.daily_usd_m.others), color.others, {
      stack: "daily",
      itemStyle: { color: color.others, decal: { symbol: "rect", color: color.surface,
        dashArrayX: [1, 0], dashArrayY: [2, 4], rotation: Math.PI / 4 } },
    }),
    plotLine("近 30 日總變化", rows.map((row) => row.rolling_30d_usd_b.total), color.blue, { yAxisIndex: 1 }),
  ];
  return {
    ...commonOptions(rows, color, (row) => {
      const notes = [statusText[row.status], `USDT  ${formatted(row.daily_usd_m.usdt, "millions")}`,
        `USDC  ${formatted(row.daily_usd_m.usdc, "millions")}`,
        `其他穩定幣  ${formatted(row.daily_usd_m.others, "millions")}`,
        `近 30 日總變化  ${formatted(row.rolling_30d_usd_b.total, "billions")}`];
      const absent = row.missing_30d_dates.total;
      if (absent?.length) notes.push(`近 30 日缺 ${shortDate(absent[0])}（共 ${absent.length} 日）`);
      if (row.anomaly.length) notes.push("流通量變動超過異常門檻");
      return notes;
    }, { right: 46 }),
    yAxis: [axis("百萬美元", color), rightAxis("十億美元", color)], series,
  };
}

function fngOptions(data, color) {
  const rows = data.series.fng;
  const bands = [[0, 25, "band-low"], [25, 45, "band-mid-low"], [45, 55, "band-neutral"],
    [55, 75, "band-mid-high"], [75, 100, "band-high"]];
  return {
    ...commonOptions(rows, color, (row) => [
      present(row.value) ? `指數  ${row.value} / 100` : "缺資料",
      `近 30 日平均  ${formatted(row.mean_30d, "mean")}`,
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
      `日費率換算成年率  ${formatted(row.apr, "percent")} · ${statusText[row.status]}`,
      `近 7 日平均  ${formatted(row.avg_apr_7d, "percent")} · ${row.valid_days_7d} 個有效日`,
      `來源  ${provider(row.source)}`,
    ]),
    yAxis: axis("年化費率", color, { suffix: "%" }),
    series: [
      plotLine("日費率換算成年率", rows.map((row) => present(row.apr) ? row.apr * 100 : null), color.accent),
      plotLine("近 7 日平均", rows.map((row) => present(row.avg_apr_7d) ? row.avg_apr_7d * 100 : null), color.violet),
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
  if (macroCharts.size) createMacroCharts();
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

const macroPlots = [
  { id: "chart-macro-rebased", title: "九檔標的基準化走勢", options: macroRebasedOptions },
  { id: "chart-macro-ratios", title: "兩組信用比值基準化走勢", options: macroRatioOptions },
];
const macroCharts = new Map();
const macroWindows = ["30", "90", "130"];
const macroGroups = { shadow: "影子銀行與私募信貸", benchmark: "比較基準", credit: "債券基金" };
const tickerLabels = {
  SPY: "美股大盤", XLF: "美國金融股", BIZD: "私募信貸基金",
  ARCC: "艾瑞斯資本", ARES: "艾瑞斯資管", OWL: "藍貓頭鷹", APO: "阿波羅資管",
  HYG: "高收益公司債", IEI: "中期美國公債",
};
const ratioLabels = { "BIZD/XLF": "私募信貸對金融股", "HYG/IEI": "高收益債對美債" };
const signalNames = ["平穩", "留意", "承壓"];
const signalStates = ["calm", "watch", "stress"];
const signalGuides = {
  bizd_xlf_30d: {
    title: "私募信貸對大型金融股 · 近 30 日",
    description: "用 BIZD／XLF 比較影子銀行與以大銀行為代表的傳統金融股。",
    direction: "往上代表私募信貸跑贏大銀行，往下代表落後，可能是影子銀行先受傷的跡象。",
    format: "percent",
  },
  hyg_iei_30d: {
    title: "高收益債對美國公債 · 近 30 日",
    description: "用 HYG／IEI 比較垃圾債與期限相近的安全美債，從債市看企業借貸的風險偏好（與股市無直接關係）。",
    direction: "往上代表市場更敢冒險，往下代表市場更擔心企業違約，信用利差可能擴大。",
    format: "percent",
  },
  basket_excess_30d: {
    title: "私募信貸籃子對美股大盤 · 近 30 日",
    description: "4 檔私募信貸相關股票的平均報酬，減去美股大盤（SPY）的報酬。",
    direction: "往上代表相對大盤表現改善，往下代表變弱。負值代表跑輸大盤的警訊，但個股雜訊較多，建議搭配其他訊號一起看。",
    format: "points",
  },
  bizd_drawdown_130d: {
    title: "私募信貸基金距高點跌幅 · 近 130 日",
    description: "看一籃子 BDC 的基金（BIZD）距離近 130 個日曆日高點（約 4 個多月）跌了多少。",
    direction: "往上接近 0 代表靠近高點，往下代表離高點越遠、壓力越大。",
    format: "percent",
  },
};
let macro;
let macroWindow = "90";
let macroResizeObserver;

function macroReading(stress, freshness) {
  if (stress.state === "stale") return "信用資料已過期。下方保留上次的數值，請等更新後再判讀目前的壓力。";
  if (stress.state === "unavailable") {
    return `目前只有 ${stress.available_signals} 項訊號可用，至少需要 3 項才能判讀整體信用壓力。`;
  }
  const stressed = stress.signals.filter((signal) => signal.level === 2).length;
  const watch = stress.signals.filter((signal) => signal.level === 1).length;
  const readings = {
    calm: watch > 0 ? "單一留意訊號尚未觸發整體警示。" : "目前未出現轉弱訊號，信用環境平穩。",
    watch: "已出現轉弱跡象，接下來可看其他訊號是否也走弱。",
    stress: "多個訊號同時顯示壓力，企業借貸市場的風險升高。",
  };
  const reading = Object.hasOwn(readings, stress.state) ? readings[stress.state] : "目前無法判讀整體信用壓力。";
  const delayed = freshness === "delayed" ? "資料更新有延遲，這是根據最近可用資料的解讀。" : "";
  return `可用的 ${stress.available_signals} 項訊號中，${stressed} 項承壓、${watch} 項留意。${reading}${delayed}`;
}

function renderMacroSummary(data) {
  const { stress, freshness } = data;
  show("macro-asof", `美東 ${data.asof} · 上次更新 ${taipei(freshness.last_success_utc)}（台北）`);
  show("macro-stress", stress.label);
  byId("macro-stress").dataset.stress = stress.state;
  const meta = [`${stress.available_signals} / 4 項訊號可用`];
  if (stress.state === "stale") meta.push(`上次燈號為 ${stress.computed_label}`);
  else if (stress.changed_on) meta.push(`自 ${stress.changed_on} 起`);
  if (data.asof !== data.expected_date) meta.push(`應到 ${data.expected_date}`);
  show("macro-stress-meta", meta.join(" · "));
  const reading = byId("macro-stress-reading");
  if (reading) reading.textContent = macroReading(stress, freshness.state);
  const grid = byId("macro-signals");
  grid.dataset.stress = stress.state;
  grid.replaceChildren(...stress.signals.map((signal) => {
    const guide = signalGuides[signal.key];
    const card = element("article", null, "metric");
    const title = element("h4", guide.title);
    title.id = `macro-signal-${signal.key}-title`;
    card.setAttribute("aria-labelledby", title.id);
    const line = element("div");
    const value = element("strong", formatted(signal.value, guide.format));
    if (signal.value) value.dataset.sign = signal.value > 0 ? "positive" : "negative";
    const level = element("span", signalNames[signal.level] || "資料不足");
    level.dataset.stress = signalStates[signal.level] || "unavailable";
    if (signal.level !== signal.raw_level) level.textContent += "（緩衝中）";
    line.replaceChildren(value, level);
    const high = data.kpis[signal.key].high_date;
    const details = element("details", null, "channel-help signal-details");
    details.append(element("summary", "門檻與日期"));
    details.append(element("p", `留意 ${formatted(signal.watch, guide.format)} · 承壓 ${formatted(signal.stress, guide.format)}`));
    details.append(element("p", signal.base_date ? `${signal.base_date} 至 ${signal.end_date}` : "缺少基準日"));
    if (high) details.append(element("p", `高點 ${high}`));
    if (signal.reason) details.append(element("p", signal.reason));
    card.replaceChildren(title, line, element("p", guide.description),
      element("p", guide.direction, "chart-guide"), details);
    return card;
  }));
}

function renderMacroStatus(data) {
  show("macro-freshness", freshnessLabels[data.freshness.state]);
  byId("macro-freshness").dataset.state = data.freshness.state;
  const notes = [
    ...data.errors.map((e) => `${e.ticker} · ${e.message} · 上次成功 ${taipei(e.last_success_utc)}`),
    ...data.notices.map((n) => [n.ticker, n.label].filter(Boolean).join(" · ")),
  ];
  byId("macro-notices").replaceChildren(...notes.map((text) => element("li", text)));
  byId("macro-notices").hidden = !notes.length;
  byId("macro-sources").replaceChildren(...data.sources.map((source) => {
    const item = element("li", source.label);
    let url;
    try { url = new URL(source.url); } catch { return item; }
    if (url.origin === "https://finance.yahoo.com" && !url.username && !url.password) {
      const link = element("a", source.label);
      link.href = url.href;
      item.replaceChildren(link);
    }
    return item;
  }));
  byId("macro-methodology").replaceChildren(...data.methodology.flatMap(({ label, text }) =>
    [element("dt", label), element("dd", text)]));
  show("macro-disclaimer", data.disclaimer);
}

function renderMacroTable(data, key) {
  const w = data.windows[key];
  show("macro-table-caption", `各標的表現 · ${key} 個日曆日`);
  byId("macro-table-body").replaceChildren(...data.tickers.map((item) => {
    const t = item.ticker;
    const row = element("tr");
    const name = element("th", t);
    name.setAttribute("scope", "row");
    if (Object.hasOwn(tickerLabels, t)) name.append(element("small", tickerLabels[t], "ticker-name"));
    const latest = element("td", item.latest_date || "—");
    const notes = [item.stale && "較舊", item.has_partial_bar && "盤中資料未計入",
      w.insufficient.includes(t) && "樣本不足", item.error && `${item.error} · 上次成功 ${taipei(item.last_success_utc)}`];
    if (notes.some(Boolean)) latest.append(element("small", notes.filter(Boolean).join(" · ")));
    const values = [item.return_30d, w.window_return[t], w.drawdown[t], w.excess_vs_spy[t]];
    row.replaceChildren(name, element("td", macroGroups[item.group]), latest, ...values.map((v, index) => {
      const cell = element("td", formatted(v, index === 3 ? "points" : "percent"));
      if (v) cell.dataset.sign = v > 0 ? "positive" : "negative";
      return cell;
    }));
    return row;
  }));
}

function macroOptions(w, color, series, labels) {
  const rows = w.dates.map((date) => ({ date }));
  const label = (name) => Object.hasOwn(labels, name) ? `${name} · ${labels[name]}` : name;
  const option = commonOptions(rows, color, (_, index, points) => points.map((point) => {
    const s = series[point.seriesIndex ?? 0];
    return `${label(s.name)}  ${s.data[index]?.toFixed(3) ?? "缺資料"}`;
  }), { bottom: 64, right: 44 });
  Object.assign(option.legend, { type: "scroll", left: 4, right: 4, pageIconSize: 11,
    pageIconColor: color.muted, pageTextStyle: { color: color.muted }, formatter: label });
  return { ...option, series };
}

function macroRebasedOptions(data, key, color) {
  const w = data.windows[key];
  const colors = { BIZD: color.negative, ARCC: color.amber, OWL: color.text, ARES: color.negative,
    APO: color.amber, SPY: color.blue, XLF: color.accent, HYG: color.violet, IEI: color.muted };
  const series = data.tickers.map(({ ticker: t, group }) => {
    const type = group === "credit" ? "dashed" : ["ARES", "APO"].includes(t) ? "dotted" : "solid";
    return plotLine(t, w.rebased[t], colors[t], { lineStyle: { color: colors[t], type, width: 2 } });
  });
  const option = macroOptions(w, color, series, tickerLabels);
  option.legend.selected = { ARCC: false, OWL: false, ARES: false, APO: false };
  option.yAxis = axis("指數", color, { scale: true });
  return option;
}

function macroRatioOptions(data, key, color) {
  const w = data.windows[key];
  const series = ["BIZD_XLF", "HYG_IEI"].map((pair, index) => {
    const ink = index ? color.violet : color.negative;
    return plotLine(pair.replace("_", "/"), w.ratios[pair], ink, {
      yAxisIndex: index, lineStyle: { color: ink, width: 2, type: index ? "dashed" : "solid" },
      markLine: { silent: true, symbol: "none", label: { show: false }, data: [{ yAxis: 100 }],
        lineStyle: { color: ink, type: "dashed", opacity: 0.45 } },
    });
  });
  const option = macroOptions(w, color, series, ratioLabels);
  option.yAxis = series.map((s, index) => (index ? rightAxis : axis)(s.name,
    { ...color, muted: s.itemStyle.color }, {
      scale: true, min: (v) => Math.min(v.min, 100), max: (v) => Math.max(v.max, 100),
    }));
  return option;
}

function updateMacroCharts() {
  const color = palette();
  for (const { id, title, options } of macroPlots) {
    const option = options(macro, macroWindow, color);
    const summary = option.series.map((s) => `${s.name} ${s.data.at(-1) ?? "缺資料"}`).join("、");
    byId(id).setAttribute("aria-label", `${title}，回看 ${macroWindow} 個日曆日，期初 100，期末 ${summary}`);
    macroCharts.get(id).setOption(option, { notMerge: true });
  }
}

function createMacroCharts() {
  const theme = document.documentElement.dataset.theme === "dark" ? "dark" : undefined;
  for (const { id } of macroPlots) {
    macroCharts.get(id)?.dispose();
    macroCharts.set(id, echarts.init(byId(id), theme, { renderer: "canvas" }));
  }
  updateMacroCharts();
}

function setMacroWindow(key) {
  if (!macro || !macroWindows.includes(key)) return;
  macroWindow = key;
  try { localStorage.setItem("macroWindow", key); } catch { /* Storage is optional. */ }
  for (const w of macroWindows) byId(`macro-window-${w}`)?.setAttribute("aria-pressed", String(key === w));
  const w = macro.windows[key];
  show("macro-rebased-caption", `${w.base_date} 至 ${w.end} · 回看 ${key} 個日曆日 · 僅顯示美股交易日`);
  renderMacroTable(macro, key);
  if (macroCharts.size) updateMacroCharts();
}

function macroExpired(data, now) {
  const generated = Date.parse(data.generated_utc);
  if (!Number.isFinite(generated) || now - generated > 36 * 3600000) return true;
  const expected = data.expected_date;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(expected)) return true;

  // Match the builder's 18:00 New York cutoff regardless of the viewer's zone.
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", year: "numeric", month: "numeric", day: "numeric",
    hour: "numeric", hourCycle: "h23",
  }).formatToParts(now);
  const et = Object.fromEntries(parts.map(({ type, value }) => [type, Number(value)]));
  const day = new Date(Date.UTC(et.year, et.month - 1, et.day));
  if (et.hour < 18) day.setUTCDate(day.getUTCDate() - 1);
  const closures = new Set(data.freshness.nyse_closures);
  let lag = 0;
  while (lag < 2) {
    const date = day.toISOString().slice(0, 10);
    if (date <= expected) return false;
    if (day.getUTCDay() !== 0 && day.getUTCDay() !== 6 && !closures.has(date)) {
      lag++;
    }
    day.setUTCDate(day.getUTCDate() - 1);
  }
  return true;
}

async function loadMacro() {
  if (!byId("macro")) return;
  try {
    byId("macro-glossary-link")?.addEventListener("click", () => {
      const glossary = byId("macro-glossary");
      if (!glossary) return;
      glossary.open = true;
      // Focus after the browser handles the fragment jump.
      requestAnimationFrame(() => glossary.querySelector("summary")?.focus({ preventScroll: true }));
    });
    for (const key of macroWindows) {
      byId(`macro-window-${key}`)?.addEventListener("click", () => setMacroWindow(key));
    }
    const response = await fetch("data/macro_credit.json", { cache: "no-cache" });
    if (!response.ok) throw new Error("Macro unavailable");
    const data = await response.json();
    if (data.schema_version !== 1) {
      chartNote("macro-message", ["美股信用資料格式不相容，請重新建置。"]);
      return;
    }
    if (macroExpired(data, Date.now())) {
      data.freshness.state = "stale";
      data.stress.state = "stale";
      data.stress.label = "資料過期";
    }
    renderMacroStatus(data);
    if (!data.data_available) {
      chartNote("macro-message", ["尚無共同定稿的美股信用資料。"]);
      return;
    }
    macro = data;
    renderMacroSummary(data);
    let key;
    try { key = localStorage.getItem("macroWindow"); } catch { /* Use default. */ }
    setMacroWindow(macroWindows.includes(key) ? key : String(data.default_window));
    byId("macro-body").hidden = false;
  } catch {
    chartNote("macro-message", ["美股信用資料目前無法讀取。"]);
    return;
  }
  try {
    createMacroCharts();
    macroResizeObserver = new ResizeObserver((entries) => {
      for (const { target } of entries) macroCharts.get(target.id)?.resize();
    });
    for (const { id } of macroPlots) macroResizeObserver.observe(byId(id));
  } catch {
    byId("macro-plots").hidden = true;
    chartNote("macro-message", ["信用圖表無法載入，請參閱下方表格。"]);
  }
}

loadDashboard();
loadMacro();
