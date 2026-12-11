# Code Review — Crypto Capital Flow & Market Health Dashboard

> 審查方式：冷讀唯讀審查（未執行指令、未修改檔案、未發送網路請求、未讀取 `site/vendor/echarts.min.js`）。
> 對照基準：[AGENTS.md](file:///workspace/crypto-flow-dashboard/AGENTS.md)、[PLAN.md](file:///workspace/crypto-flow-dashboard/PLAN.md)、[DATA_SOURCES.md](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md)。
> 抽查真實資料：`data/*.json`、`site/data/status.json`、`site/data/dashboard.json`（截至 `2026-12-11 UTC`）。

---

## 快速核對總覽

| 審查面向 | 狀態 | 摘要 |
|---|---|---|
| (1) 金融數學與邊界 | ✅ 整體準確，2 處邊界待補 | ETF 30D 日曆窗＋交易日、DST 美東 01:00 閘門、穩定幣 `Decimal` 差分與 Others 恆等式（抽查 `2026-12-10`/`12-11` 與 `DATA_SOURCES.md` 吻合）、費率整點 ±60s 對齊與 ×365 年化、Freshness 門檻與雙通道 ±$0.5B 四態皆符合規格；惟資金費率間隔異常規則與 ETF 當日未收盤狀態仍有邊界缺口。 |
| (2) 冪等、原子寫入、鎖與容錯 | ❌ 有 2 項 🔴 Bug | `os.replace`＋`fsync`＋`allow_nan=False`、同輸入 byte-identical、穩定幣口徑跳變備份、失敗隔離與 exit code 設計紮實；但 **(a) `scripts/daily_update.sh` 與新環境缺少 `src/` 匯入路徑會直接 `ModuleNotFoundError`**，**(b) `_merge_daily` 忽略窗外非 `final` 列會使過期 `provisional`/`pending`/`partial` 永久卡死**。 |
| (3) 安全清單 | ✅ 合規（1 項執行期確認） | 僅對 7 個公開端點發唯讀 GET（`trust_env=False`、`allow_redirects=False`、清除 Cookie）、無金鑰與交易所 SDK、`.env` 與執行期產物皆在 `.gitignore`、前端零 `innerHTML`/外部 CDN、來源連結有 `https:`＋白名單驗證、預覽綁 `127.0.0.1`；惟嚴格 CSP `style-src 'self'` 與 ECharts 6.1.0 相容性需實機確認。 |
| (4) 測試覆蓋率 | ⚠️ 核心覆蓋佳，有盲區 | 62 項離線測試涵蓋多數核心金融計算與錄製 fixture，但 `test_daily_script.py` 注入 `PYTHONPATH` 掩蓋了 🔴#1，且缺少窗外非 `final` 升級（🔴#2）、`fng_series`、穩定幣 `full_coverage` 與部分 HTTP 錯誤分支測試。 |
| (5) 前端主題與圖表 | ✅ 整體良好，1 項圖例配色待修 | `theme-init.js` 同步執行於 `styles.css` 前無閃爍、`localStorage` 持久化含 `try/catch`、主題切換重建 ECharts、null 斷點與單位格式皆正確；ETF 日淨流長條圖的函式型 `itemStyle.color` 易致圖例色退回預設藍。 |

---

## 🔴 Must Fix

### 🔴 1. 缺少 `src/` 模組匯入路徑：新環境 CLI 與 `scripts/daily_update.sh` 會直接 `ModuleNotFoundError`

- **位置**：
  - [scripts/daily_update.sh:15-25](file:///workspace/crypto-flow-dashboard/scripts/daily_update.sh#L15-L25)、[scripts/daily_update.sh:54-56](file:///workspace/crypto-flow-dashboard/scripts/daily_update.sh#L54-L56)
  - [pyproject.toml:1-3](file:///workspace/crypto-flow-dashboard/pyproject.toml#L1-L3)
  - [README.md:9-20](file:///workspace/crypto-flow-dashboard/README.md#L9-L20)、[AGENTS.md:14-18](file:///workspace/crypto-flow-dashboard/AGENTS.md#L14-L18)
  - [tests/test_daily_script.py:37](file:///workspace/crypto-flow-dashboard/tests/test_daily_script.py#L37)（測試掩蓋原因）
- **問題描述**：
  - 專案採 `src/` layout（`src/flowdash/`），但 [pyproject.toml](file:///workspace/crypto-flow-dashboard/pyproject.toml) 只設定了 `[tool.pytest.ini_options]` 的 `pythonpath = ["src"]`（僅 `pytest` 生效），未宣告套件安裝資訊（`[build-system]`／`[project]`），且 [requirements.lock](file:///workspace/crypto-flow-dashboard/requirements.lock) 僅安裝 13 個第三方依賴，未安裝 `flowdash`。
  - [scripts/daily_update.sh](file:///workspace/crypto-flow-dashboard/scripts/daily_update.sh) 並未設定 `PYTHONPATH="$ROOT/src"`，因此第 17 行 `from flowdash.lock import LockBusy, acquire` 以及第 54／56 行的 `"$PY" -m flowdash update/build` 在乾淨環境（特別是 cron／launchd 排程或新建立的 `.venv`）無法載入 `flowdash`。
  - [tests/test_daily_script.py:37](file:///workspace/crypto-flow-dashboard/tests/test_daily_script.py#L37) 在執行腳本時主動傳入 `"PYTHONPATH": str(ROOT / "src")`，掩蓋了這個問題。
- **重現方式**：
  1. 依 [README.md](file:///workspace/crypto-flow-dashboard/README.md#L9-L19) 建立新虛擬環境並安裝依賴：`python3.13 -m venv .venv && .venv/bin/python -m pip install -r requirements.lock`。
  2. 在未預設 `PYTHONPATH` 的環境執行：
     - `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python -m flowdash build`
     - 或 `env -i PATH="$PATH" HOME="$HOME" scripts/daily_update.sh`
  3. 兩者皆會立即失敗並拋出 `ModuleNotFoundError: No module named 'flowdash'`（exit code 1）。
- **建議修法**：
  1. 在 [scripts/daily_update.sh](file:///workspace/crypto-flow-dashboard/scripts/daily_update.sh#L5-L8) 加入：
     ```bash
     export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
     ```
  2. 針對手動執行 `.venv/bin/python -m flowdash ...`：擇一處理並同步更新 [README.md](file:///workspace/crypto-flow-dashboard/README.md) 與 [AGENTS.md](file:///workspace/crypto-flow-dashboard/AGENTS.md)：
     - **選項 A（推薦）**：在 [pyproject.toml](file:///workspace/crypto-flow-dashboard/pyproject.toml) 補最小 `[project]`／`[build-system]`，並於安裝步驟補 `.venv/bin/python -m pip install --no-build-isolation --no-deps -e .`（或將對應 `.pth` 建立納入安裝指令）。
     - **選項 B**：若不希望引入 packaging 依賴，於文件中明確使用 `PYTHONPATH=src .venv/bin/python -m flowdash ...`（或在安裝步驟寫入 `.venv/lib/python3.13/site-packages/flowdash.pth`）。
  3. 移除 [tests/test_daily_script.py:37](file:///workspace/crypto-flow-dashboard/tests/test_daily_script.py#L37) 的 `PYTHONPATH` 注入（改傳乾淨環境），確認腳本自身能獨立定位 `src/`。

---

### 🔴 2. `_merge_daily` 丟棄覆寫窗外的非 `final` 列升級，停機超過視窗天數後 `provisional`／`pending`／`partial` 會永久卡死

- **位置**：[src/flowdash/store.py:121-135](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L121-L135)（特別是 L127–L134）
- **問題描述**：
  ```python
  elif before["status"] == row["status"] == FINAL:
      fields = _changed_fields(name, before, row)
      if fields:
          warn("final_revision" if key in window else "historical_drift", date=key, fields=fields)
          if key in window:
              merged[key] = row
  elif key in window:
      merged[key] = _changed_row(before, row)
  ```
  當已儲存的某日觀測仍為未定稿狀態（`btc_price` 的 `provisional`，或 `etf_flows` 的 `pending`／`partial`），若因主機關機、網路故障或休假導致停跑超過覆寫窗長度（`btc_price` 僅 3 個日曆日、`etf_flows` 僅 10 個交易日），之後無論執行 `update` 還是 `backfill --days 130`：
  - `before["status"] == row["status"] == FINAL` 為 `False`；
  - `key in window` 亦為 `False`；
  - 新抓回的 `final` 資料會被**直接忽略**，既有列永遠停留在 `provisional`／`pending`／`partial`。
  - 對 `etf_flows` 而言，單一交易日永久卡在 `pending`（`total_usd_m: null`）會連帶讓接下來連續 **30 個日曆日** 的 `ETF 30D` 與雙通道判讀全數變為 `null`；且依 [AGENTS.md §5](file:///workspace/crypto-flow-dashboard/AGENTS.md) 禁止手動修改 `data/`，系統沒有內建手段能自行修復。
- **重現方式**：
  1. 對 `btc_price` 呼叫 `upsert(tmp_path, "btc_price", [{"date": "2026-12-07", "open": 46428.48, "close": 47000.0, "source": "binance", "status": "provisional"}], datetime(2026, 12, 7, 12, tzinfo=UTC), warn)`。
  2. 4 天後於 `2026-12-11T12:00:00Z` 再次呼叫 `upsert`，帶入 `2026-12-07`（`status: "final", close: 47428.06`）與 `2026-12-08..11`。此時 `window` 僅含 `2026-12-09..11`。
  3. 檢查 `data/btc_price.json`：`2026-12-07` 仍維持 `status: "provisional", close: 47000.0`。
  4. 對 `etf_flows` 同理：存入某日 `status: "pending", total_usd_m: None`，11 個交易日後傳入含該日 `status: "final"` 的完整序列，該日永遠維持 `pending`。
- **建議修法**：
  將 [src/flowdash/store.py:133](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L133) 改為允許所有尚未定稿（`before["status"] != FINAL`）的列接受更新／定稿升級：
  ```python
  elif before["status"] != FINAL or key in window:
      merged[key] = _changed_row(before, row)
  ```
  覆寫窗的用途是保護已 `final` 歷史不被靜默覆寫，而非鎖死未定稿列；`_changed_row`（L116）已確保 `FINAL` 絕不會被降級為非 `FINAL`。並於 [tests/test_store.py](file:///workspace/crypto-flow-dashboard/tests/test_store.py) 補上窗外 `provisional/pending -> final` 升級測試。

---

## 🟡 Should Fix

### 🟡 1. Binance → Bybit 備援於日常 `update` 會產生大量誤報 `historical_drift` 與不必要的現貨↔永續反覆覆寫

- **位置**：
  - [src/flowdash/update.py:43](file:///workspace/crypto-flow-dashboard/src/flowdash/update.py#L43)、[src/flowdash/update.py:54](file:///workspace/crypto-flow-dashboard/src/flowdash/update.py#L54)
  - [src/flowdash/sources/bybit.py:19](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/bybit.py#L19)
  - [src/flowdash/store.py:96-100](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L96-L100)、[src/flowdash/store.py:175-195](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L175-L195)
- **問題描述**：
  1. **BTC 價格**：日常 `update`（`days=None`）呼叫 `fetch_klines(client, max(4, days or 130))`，仍固定抓 130 筆（切到 Bybit 時更因 `limit = 200` 抓回 200 筆）。一旦 Binance 暫時回 451 改走 Bybit，`_merge_daily` 會拿 Bybit 永續價格逐日比對 127 筆窗外已定稿的 Binance 現貨資料，於 `status.json` 與 UI 產生約 **127 筆 `historical_drift` 雜訊**；同時窗內近 2 個已定稿的 Binance 現貨日也會被覆寫為帶基差的 Bybit 永續價，待下次 Binance 恢復又被覆寫回來。
  2. **資金費率**：日常 `update` 取 `lookback = 3`（涵蓋 `today - 3` 共 4 個 UTC 日），但 `_merge_funding` 以 `midnight(day) >= now - 3 * DAY` 判斷是否在 72 小時窗內。只要執行時間晚於 `00:00:00 UTC`（幾乎所有排程時點），`today - 3` 必為 `within = False`，導致每次 Bybit 備援都會對 `today - 3` 誤報 `historical_drift`。
- **建議修法**：
  - `_price` 在日常 `update`（`days is None`）時僅需抓覆寫窗所需筆數（例如 `days or 4`），且 `bybit.fetch_klines` 使用 `limit = min(days, 200)` 而非寫死 `200`。
  - 評估已 `final` 的主來源（Binance 現貨）日 K 在備援日是否應保留不覆寫（僅用 Bybit 補新日／更新 `provisional`），避免現貨與永續基差來回翻跳；或至少對跨源比對不觸發窗外 `historical_drift` 警報疲勞。
  - `_funding` 日常 `update` 保留日期範圍應與 `_merge_funding` 的 72 小時邊界對齊，或將跨源切換的 `historical_drift` 限縮於同源歷史差異。

---

### 🟡 2. 資金費率間隔異常偵測（`funding.py`）有雙漏點漏網與合法切週期誤報邊界

- **位置**：[src/flowdash/sources/funding.py:25-32](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/funding.py#L25-L32)、[src/flowdash/validate.py:82-92](file:///workspace/crypto-flow-dashboard/src/flowdash/validate.py#L82-L92)
- **問題描述**：
  ```python
  if interval and (
      interval > 24 or (interval > 8 and interval not in neighbors)
      or (neighbors and interval > max(neighbors))
  ):
      warn("funding_interval_anomaly", hour=hour, provider=source)
      interval = None
  ```
  1. **雙漏點逃過 24h 驗證**：若因資料缺漏出現相鄰兩段 16 小時間隔（例如第 1 天漏 `08:00`、第 2 天漏 `00:00`，產生 `gaps = [..., 8, 16, 16, 8]`），因 `16 in neighbors` 且 `16 <= max(neighbors)`，兩筆 `16` 都不會被攔下；第 1 天 `[00:00 (8h), 16:00 (16h)]` 的 `sum(intervals) == 24` 且時差相符，會被 `complete_funding_day` 誤判為完整有效日並算出短少的日費率與 APR。
  2. **合法 4h → 8h 切換末筆誤報**：若交易所將結算週期從 4h 調回 8h，在剛切換後最新一筆（`gaps = [..., 4, 8]`）因 `neighbors = [4]`、`8 > max(neighbors)`，會誤觸 `funding_interval_anomaly` 將合法的 8h 結算標為 `None`（直到再過 8 小時下一次更新才修復）。
- **建議修法**：
  永續合約合法結算週期皆為 24 的正因數（實務為 `{1, 2, 4, 8}`，不會有 `16h`）。建議將規則改為明確白名單 `interval not in (1, 2, 4, 8)`（或至少要求 `24 % interval == 0 and interval <= 8`），即可同時堵住 16h 雙漏點並消除 4h → 8h 切換誤報。

---

### 🟡 3. 警告類事件未觸發桌面通知且會在下一次 `update` 被清空，與「不靜默失敗」精神有落差

- **位置**：[scripts/daily_update.sh:59-64](file:///workspace/crypto-flow-dashboard/scripts/daily_update.sh#L59-L64)、[src/flowdash/update.py:118](file:///workspace/crypto-flow-dashboard/src/flowdash/update.py#L118)
- **問題描述**：
  - [PLAN.md §5.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L186) 規範 `sum_check_failed`、`anomaly`、`historical_drift`、`methodology_shift` 皆須通知。目前 `update` 發生上述警告時回傳 exit 0，`daily_update.sh` 僅在 `update_rc != 0 || build_rc != 0` 時執行 `osascript`，導致 macOS 上這些重要異常不會彈出桌面通知。
  - 更重要的是，[src/flowdash/update.py:118](file:///workspace/crypto-flow-dashboard/src/flowdash/update.py#L118) 每次更新都會以當次 `warnings` 覆寫 `entry["warnings"]`。若 13:30 發生 `methodology_shift` 或 `final_revision`，22:00 再次成功更新後（該次無新跳變），`status.json` 與 UI `notices` 中的紀錄即被清空，使用者若晚上 23:00 才看儀表板將完全看不到發生過口徑跳變或定稿修正（只剩 `logs/`）。
- **建議修法**：
  - 在 `status.json` 保留最近一段期間（例如最近 7 天）的關鍵事件摘要（`methodology_shift`、`final_revision`、`historical_drift`、`sum_check_failed`），供 `build` 呈現於 UI `notices` 並自動過期淘汰。
  - 在 `daily_update.sh`（macOS 分支）檢查 `status.json` 本次是否出現需關注警告，一併發送 `osascript` 通知。

---

### 🟡 4. ETF 日淨流長條圖的函式型 `itemStyle.color` 易使 ECharts 圖例色與 `ETF 30D` 折線撞色

- **位置**：[site/app.js:186-188](file:///workspace/crypto-flow-dashboard/site/app.js#L186-L188)、[site/app.js:226-231](file:///workspace/crypto-flow-dashboard/site/app.js#L226-L231)
- **問題描述**：
  ```javascript
  plotBar("ETF 日淨流", rows.map((row) => row.daily_usd_m), color.usdt, {
    itemStyle: { color: ({ value }) => value < 0 ? color.negative : color.usdt },
    markLine: pendingMarker,
  }),
  ```
  傳入 `extra` 的 `itemStyle` 覆寫了 `plotBar` 原本的 `itemStyle: { color: color.usdt }`，且 series 根層級未設 `color`。在 ECharts 5/6 中，當 `itemStyle.color` 為函式且未提供 series 靜態 `color` 時，圖例（legend）色塊會退回主題預設調色盤第一色（藍色），與同一張圖上的 `ETF 30D` 折線（`color.blue`）顏色接近而造成混淆。
- **建議修法**：
  在 series 上保留靜態 `itemStyle: { color: color.usdt }`（或於 series 層設定 `color: color.usdt`），並對負值資料改採 per-datum 物件 `{ value: v, itemStyle: { color: color.negative } }`，讓圖例明確顯示正值主色且不依賴函式回呼。

---

### 🟡 5. ETF 90D 序列在美東尚未開盤／未收盤時標為 `missing`（「缺資料」）

- **位置**：[src/flowdash/build.py:87](file:///workspace/crypto-flow-dashboard/src/flowdash/build.py#L87)、[src/flowdash/compute.py:36-42](file:///workspace/crypto-flow-dashboard/src/flowdash/compute.py#L36-L42)
- **問題描述**：
  `make_dashboard` 以 `end = now.astimezone(UTC).date()` 產生 90D 軸。在 UTC `00:00–05:00`（美東仍為前一日）或日常排程 13:30／22:00 Asia/Taipei（美股尚未收盤、Farside 尚未建立當日列）時，`etf_series` 會將該尚未結算的交易日判定為 `status: "missing"`，前端 tooltip 會顯示「缺資料」且 `missing_dates` 列出該日，容易讓使用者誤以為資料管線漏抓。
- **建議修法**：
  在 `etf_series` 傳入 `now`（或 `expected_etf_date(now)`）：對於尚未超過 `etf_gate(day)` 且 `row is None` 的交易日，標示為 `pending`（或新增 `unopened`／`awaiting` 狀態）以區分真正缺漏的歷史交易日；其 `rolling_30d_usd_b` 維持 `null` 不變。

---

### 🟡 6. 嚴格 CSP `style-src 'self'` 與 ECharts 6.1.0 的執行期相容性需實機確認

- **位置**：[site/index.html:6](file:///workspace/crypto-flow-dashboard/site/index.html#L6)、[site/app.js:204](file:///workspace/crypto-flow-dashboard/site/app.js#L204)、[site/app.js:327](file:///workspace/crypto-flow-dashboard/site/app.js#L327)
- **問題描述**：
  [site/index.html:6](file:///workspace/crypto-flow-dashboard/site/index.html#L6) 設定了不含 `'unsafe-inline'` 的 `style-src 'self'`。`app.js` 已刻意使用 `renderer: "canvas"` 與 `tooltip.renderMode: "richText"` 避開 HTML tooltip 內嵌樣式，設計相當謹慎；但 ECharts／zrender 在初始化 canvas 容器與 resize 時通常會操作 `dom.style.cssText`，在嚴格 `style-src 'self'` 下部分瀏覽器會攔截 `style.cssText` 並產生 CSP console error（本次冷讀審查依規則未讀 `echarts.min.js` 且未開瀏覽器驗證）。
- **建議修法**：
  實際以本機預覽伺服器在 Chrome／Safari 開啟 DevTools 檢查 Console 與圖表尺寸縮放是否零 CSP 違規；若出現 `style-src` 違規，依 [PLAN.md §5.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L172) 決定最小放寬範圍（優先嘗試 `style-src 'self'; style-src-attr 'unsafe-inline'`，並於文件紀錄理由）。

---

### 🟡 7. 關鍵邊界測試覆蓋缺口

- **位置**：[tests/test_store.py](file:///workspace/crypto-flow-dashboard/tests/test_store.py)、[tests/test_compute.py](file:///workspace/crypto-flow-dashboard/tests/test_compute.py)、[tests/test_sources.py](file:///workspace/crypto-flow-dashboard/tests/test_sources.py)、[tests/test_daily_script.py](file:///workspace/crypto-flow-dashboard/tests/test_daily_script.py)
- **問題描述**：
  雖然既有 62 項測試品質高，但數個規格明確要求或實作已包含防禦的關鍵分支尚無測試保護：
  1. `store.py`：缺少窗外 `provisional/pending/partial -> final` 升級測試（直接導致 🔴#2 漏網）；缺少穩定幣 `full_coverage`（[validate.py:24-34](file:///workspace/crypto-flow-dashboard/src/flowdash/validate.py#L24-L34) 非 null 筆數下降或 final 欄位變 null 拒寫）、`_merge_stable` 同日第二次口徑跳變 hash 備份檔名（[store.py:142-144](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L142-L144)）與跳變缺日／降級拒寫測試、`fng` 2 日覆寫窗測試。
  2. `compute.py`：`fng_series`（30D 均值與缺日 → `None`）與 `calendar_unavailable`（超出 2024–2030）完全沒有直接單元測試。
  3. `http.py` 與 `sources/`：`SSLError` 快速失敗、`408` 重試、重試耗盡拋 `DataError`、無效 JSON 拋 `DataError`、`binance/bybit.fetch_klines` 多頁分頁、Farside 非 0 休市列拒寫皆未測。
  4. `daily_update.sh`：除 🔴#1 的 `PYTHONPATH` 注入外，未測 `update=0, build!=0` 與 `update=0, build=0` 的退出碼行為。
- **建議修法**：
  針對上述缺口補齊離線單元測試，特別優先補上 🔴#1 與 🔴#2 的回歸測試。

---

## 🟢 Nice to have

1. **分頁迴圈加最大頁數上限**：[src/flowdash/sources/bybit.py:47](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/bybit.py#L47) 與 [src/flowdash/sources/binance.py:60](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/binance.py#L60) 已有單調推進防呆，依 [PLAN.md §1.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L62) 再加上限頁數（例如 `max_pages = 20`）可在異常 API 回傳極小頁數時快速中止。
2. **Farside 全 `-` 但 `Total` 非 0 時發出警告**：[src/flowdash/sources/farside.py:71-72](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/farside.py#L71-L72) 目前當 `not values` 時直接設 `pending` 並丟棄 `Total`；若 `total not in (None, 0)`，記一筆 warning 可及早發現網頁結構異動。
3. **穩定幣早期歷史（單幣為 `null`）的單幣上界檢查**：[src/flowdash/sources/defillama_stables.py:34](file:///workspace/crypto-flow-dashboard/src/flowdash/sources/defillama_stables.py#L34) 與 [src/flowdash/validate.py:53](file:///workspace/crypto-flow-dashboard/src/flowdash/validate.py#L53) 僅在三欄皆非 `None` 時檢核 `Others >= 0`；在 2017–2018 年 `usdc is None` 期間也可順手驗證 `usdt <= total`（反之亦然）。
4. **`update.py` 統一對 `clock()` 轉 UTC**：[src/flowdash/store.py:220](file:///workspace/crypto-flow-dashboard/src/flowdash/store.py#L220) 與 [src/flowdash/build.py:86](file:///workspace/crypto-flow-dashboard/src/flowdash/build.py#L86) 均會呼叫 `.astimezone(UTC)`，但 [src/flowdash/update.py:46, 55, 63, 83, 106](file:///workspace/crypto-flow-dashboard/src/flowdash/update.py#L46) 直接使用 `.date()`。目前預設 `utc_now()` 皆為 UTC 故不致出錯，統一於 `update.py` 轉 UTC 可讓介面契約一致。
5. **Freshness badge 顯示最新觀測日期**：`dashboard.json` 的 `badges` 已輸出 `latest_observation` 與 `expected_date`，[site/app.js:125-132](file:///workspace/crypto-flow-dashboard/site/app.js#L125-L132) 可加在文字或 `title` 屬性中，方便快速核對各來源最新日期。
6. **ETF 圖表支援多日 `pending`/`partial` 標示**：[site/app.js:99](file:///workspace/crypto-flow-dashboard/site/app.js#L99) 與 [site/app.js:220](file:///workspace/crypto-flow-dashboard/site/app.js#L220) 以 `.at(-1)` 僅標示最後一個未定稿交易日，改為繪製所有未定稿日可覆蓋罕見連續兩日未定稿情形。
7. **`site/app.js` 細節強化**：[site/app.js:137](file:///workspace/crypto-flow-dashboard/site/app.js#L137) 的 `new URL(source.url)` 可加 `try/catch` 避免單一異常連結字串讓整頁渲染中止；[site/app.js:201](file:///workspace/crypto-flow-dashboard/site/app.js#L201) 的 `xAxis.axisLabel.interval` 在跨過 700px 視窗縮放時未重算（目前已有 `hideOverlap: true` 防止重疊）。

---

## 總結

這份實作整體完成度很高：程式碼結構精簡清楚、無過度抽象，金融數學與資料誠信規則（`Decimal` 計算、Others 恆等式、ETF 30D 日曆窗／交易日加總、美東 DST 01:00 閘門、費率 ±60s 對齊與 24h 單源聚合、不補值不內插、原子寫入與 `allow_nan=False`、唯讀安全邊界與零 `innerHTML`）落實得非常到位，抽查真實回補的 `data/*.json` 與 `site/data/dashboard.json` 數值也與 `DATA_SOURCES.md` 一致。

在投入日常排程使用前，建議**務必先修完 2 項 🔴 Must Fix**：
1. 補齊 `scripts/daily_update.sh` 與新環境安裝流程的 `src/` 匯入路徑（並移除 `test_daily_script.py` 掩蓋問題的 `PYTHONPATH` 注入），避免在乾淨 `.venv` 或排程環境啟動即報 `ModuleNotFoundError`；
2. 修正 `store.py` `_merge_daily` 讓覆寫窗外尚未定稿的 `provisional`/`pending`/`partial` 列能順利升級為 `final`，避免停機超過 3–10 天後歷史資料永久卡死、連帶汙染 ETF 30D。

其餘 🟡 Should Fix（特別是備援切源的 `historical_drift` 雜訊、警告通知持久化、資金費率 `16h` 雙漏點防護、以及實機驗證 `style-src 'self'` 與 ECharts 6.1.0 相容性）則可排入下一批加固並補齊對應測試。

## 修正紀錄（Codex）

| 審查項目 | 處理結果 |
|---|---|
| 🔴 1 匯入路徑 | 已修正。補上 setuptools 的 `src/` layout 與 NYSE 日曆資源，移除根目錄符號連結。使用本機 wheel 離線安裝 editable，從 `/tmp` 成功啟動 CLI。每日腳本自行匯出 `PYTHONPATH`，測試從其他工作目錄啟動並覆蓋兩階段全成功及各自失敗的退出碼。README 與 AGENTS.md 已同步操作指令。 |
| 🔴 2 日資料更新 | 已修正。窗外未定稿列可更新及升級，`final` 列保留定稿狀態。回歸測試涵蓋價格 `provisional` 與 ETF `pending`／`partial` 升級。 |
| 🟡 1 價格備援與費率視窗 | 已修正。價格日更請求 4 筆，回補依 `days` 請求，Bybit 單頁上限 200 筆。備援保留 Binance 已定稿的現貨列並補齊新日及暫定日。費率日更依 UTC 日起點對齊 72 小時窗，跨源差異免記 `historical_drift`。回歸測試涵蓋請求筆數、切源、UTC 午夜邊界與同源修正。 |
| 🟡 2 資金費率間隔 | 已修正。接受 1、2、4、8 小時，其他已觀測間隔發出 `funding_interval_anomaly` 並記為 null。舊資料中不符白名單的間隔也不能用於日費率或 APR。已測連續兩段 16 小時與 4→8 小時切換。 |
| 🟡 3 警告持久化與通知 | 延後。警告留存與桌面通知屬後續工作。 |
| 🟡 4 ETF 日淨流圖例 | 已修正。長條圖圖例採靜態綠色，30D 折線維持藍色，負值透過單筆樣式呈現。已測圖表設定與 null 值。 |
| 🟡 5 ETF 閘門前空列 | 已修正。閘門前無 Farside 列的交易日顯示 `pending`，當日淨流與 30D 留白，缺漏提示只列出已到期日。已測閘門前與到點的狀態，以及 UTC 日期已換日但美東尚未換日的情境。 |
| 🟡 6 CSP | 已驗證。依外部 Chrome 實機結果，Console 零錯誤。 |
| 🟡 7 邊界測試 | 已補測穩定幣覆蓋與口徑跳變、同日多次備份、FNG 兩日覆寫及 30D 均值、NYSE 日曆範圍、HTTP 錯誤、日 K 分頁、Farside 休市資料及每日腳本退出碼。 |
| 🟢 1 分頁頁數上限 | 延後。 |
| 🟢 2 Farside 全 `-` 且 Total 非零 | 已修正。交易日列維持 `pending` 並發出 `sum_check_failed`。已測正值、負值、零與空值。 |
| 🟢 3 穩定幣單幣上界 | 延後。 |
| 🟢 4 `clock()` 全面轉 UTC | 延後。費率日更已按 UTC 計算 72 小時邊界。 |
| 🟢 5 Freshness 觀測日期 | 延後。 |
| 🟢 6 ETF 多日未定稿標記 | 延後。 |
| 🟢 7 來源 URL 與圖表縮放 | 已修正來源 URL。解析失敗時以純文字呈現，後續來源仍可渲染。已測解析錯誤及連結白名單，跨視窗寬度重算 X 軸標籤延後。 |

離線驗證結果為 `.venv/bin/pytest -q` **99 項通過**。`data/*.json` 與 `site/vendor/echarts.min.js` 的 SHA-256 均與修正前相符。
