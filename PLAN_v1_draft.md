# PLAN.md — Crypto Capital Flow & Market Health Dashboard

> 狀態：草案，待 Alex 核准（見 §7 開放決策）。撰寫日：2026-12-12（Asia/Taipei）。
> 所有來源與數字以 `DATA_SOURCES.md`（2026-12-11 UTC 實測）為準；本文件不新增未驗證來源。標「待確認」者需實作時再驗證。

## 1. 資料來源、Schema、冪等更新與 90D 回補

### 1.1 採用來源（皆免金鑰、唯讀）
| 資料 | 主來源 | 備援 | 關鍵怪癖（實測） |
|---|---|---|---|
| BTC ETF 日淨流 | Farside `bitcoin-etf-flow-all-data/`（HTML 爬取） | **無自動備援**；Bitbo 僅人工交叉核對 | 單位 US$m；`(x)`＝負、`-`＝無資料、千分位逗號；末列 `Total` 累計需排除；**最新日全為 `-` 且 Total 顯示 `0.0` ＝ pending → null，不是 0**；美股假日／週末無列；欄位會新增（如 MSBT）→ 以表頭名稱對應 |
| 穩定幣流通量 | DeFiLlama `stablecoincharts/all`、`?stablecoin=1`（USDT）、`?stablecoin=2`（USDC） | 無 | 只有流通量，**淨流量需自算差分**；最新點為當日即時快照（provisional），隔日可能修正；偶有回溯修正／新資產納入造成跳動 |
| 恐懼貪婪 | Alternative.me `fng/?limit=N` | 無 | `value` 為字串；最新一筆會在 `time_until_update` 後改變 |
| BTC 價格 | Binance `klines 1d` | CoinGecko `market_chart`（有 429 風險） | 最新 K 線未收盤；Binance 在美國 IP 會 451 |
| 永續資金費率 | Binance `fapi/v1/fundingRate` | OKX → Bybit | 每 8h 一筆；需自行做日聚合 |
| DeFi TVL | DeFiLlama `v2/historicalChainTvl` | 無 | 以 USD 計價，會隨幣價漲跌 |

不採用：SoSoValue（403）、Coinglass API（500）、Binance OI 歷史（只回 30 筆）、BTC Dominance（無免金鑰 90D 歷史，最多顯示當日現值，預設不放）。

### 1.2 儲存格式：`data/*.json`（每個來源一檔，git 可 diff）
資料量小（每序列數百列），選 JSON 而非 SQLite：可直接讀、diff 可審查、前端好吃。共通外層：
```json
{ "schema_version": 1, "source": "farside", "source_url": "...", "unit": "USD_m",
  "date_basis": "US/Eastern trading day", "last_success_utc": "2026-12-12T01:30:05Z",
  "rows": [ ... 依 date 遞增排序、date 唯一 ... ] }
```
| 檔案 | rows 欄位 |
|---|---|
| `data/etf_flows.json` | `date`、`status`(`final`/`pending`)、`total_usd_m`(number\|null)、`by_fund`({IBIT: number\|null, …})、`sum_check_diff`、`fetched_utc`、`revision` |
| `data/stablecoins.json` | `date`(UTC)、`status`(`final`/`provisional`)、`total_circ_usd`、`usdt_circ_usd`、`usdc_circ_usd`、`fetched_utc`、`revision` |
| `data/fng.json` | `date`(UTC)、`status`、`value`(int)、`classification` |
| `data/btc_price.json` | `date`(UTC)、`status`(`final`/`intraday`)、`open`、`close`、`source` |
| `data/funding.json` | `funding_time_utc`（主鍵）、`rate`、`source`(`binance`/`okx`/`bybit`) |
| `data/defi_tvl.json` | `date`(UTC)、`status`、`tvl_usd` |
| `data/revisions.jsonl` | 只增不改：`{ts, file, key, field, old, new}`，記錄每次覆寫 |

原則：**只存原始正規化值**（流通量、ETF 日值、費率）；淨流量、Others、滾動值、年化等**衍生值一律由 compute 階段產生**到 `site/data/dashboard.json`，不回寫 `data/`。

### 1.3 Upsert 與回溯覆寫視窗
- 主鍵：`date`（funding 為 `funding_time_utc`）。寫入採「讀舊檔 → 合併 → 排序 → 寫入暫存檔 → `os.replace` 原子替換」。
- **冪等**：同樣的來源回應重跑，輸出檔案 byte-identical（排序固定、key 排序、`fetched_utc` 僅在值變動時更新）。
- **覆寫視窗**（視窗內新值可覆寫並 `revision+1`、寫 `revisions.jsonl`）：
  | 來源 | 視窗 |
  |---|---|
  | ETF | 最近 10 個交易日列（Farside 可能補值或修正；pending → final） |
  | 穩定幣 | 最近 7 個日曆日（DATA_SOURCES 建議 ≥3，取寬鬆值） |
  | FNG／價格／TVL | 最近 3 個日曆日 |
  | 資金費率 | 最近 72 小時 |
- **視窗外**的歷史值若與來源不同：**不覆寫**，記 warning（`historical_drift`）並列入通知，交 Alex 判斷（遵守「data/ 不得手動改寫」）。
- **永不刪列**：來源回應少了某日 → 保留舊列並警告；若回應列數比既有視窗少 >20%，整個來源本次更新作廢。

### 1.4 90D 回補
- `backfill --days 120`：抓 120 個日曆日（90D 顯示 + 30D 滾動暖機，確保圖表第一天的 30D 值也是完整的）。
- Farside all-data 本身含 2024-01-11 起全歷史、穩定幣含 2017 起 → 回補即「全抓後裁切」；是否保留全歷史見 §7。
- Alternative.me 用 `limit=120`；Binance klines `limit=120`；funding `limit=1000`（約 166 天）。

### 1.5 驗證（validate）與失敗降級
- 結構：表頭須含 `Date` 與 `Total`；日期可解析；數值可解析；同日不重複。
- ETF sanity：`|Total − Σ各基金| ≤ 0.2`（四捨五入誤差，門檻待確認）否則標 `sum_check_failed` 並通知（仍以 `Total` 為準，不改值）。
- 穩定幣 sanity：單日 |Δtotal| > 2% 流通量 → 標 `anomaly`（可能是 DeFiLlama 重新納入資產），UI 顯示註記，不刪不改。
- 各來源**獨立**：一個失敗不影響其他；失敗者保留上次資料、badge 轉黃／紅、整體 exit code ≠ 0 並通知。
- 備援切換（價格、資金費率）：主來源連續 3 次重試失敗才換下一個；資料列記 `source`；**同一 UTC 日的資金費率不混用交易所**（湊不齊 3 筆同源 → 當日 null）。
- HTTP：timeout 20s、最多 3 次指數退避（2s/4s/8s）、固定 User-Agent（`crypto-flow-dashboard/0.1 (personal, read-only)`）、不帶任何 Cookie／金鑰；每來源每次執行只請求一次（成功時）。

## 2. 穩定幣：要不要拆 USDT／USDC／Others？——建議：**要拆，三層呈現**

### 2.1 先誠實回答「PVP 還是 PVE」
- PVE＝有場外新資金進來，大家可以一起賺；PVP＝存量資金互割。**穩定幣淨增發／銷毀本身無法直接判定 PVP/PVE**，原因：
  1. 增發 ≠ 進場：發行商預先鑄造、放在庫存或做支付（Tron 上的 USDT 大量用於新興市場匯款），不一定進交易所或買幣。
  2. 銷毀 ≠ 離場：可能是套利贖回、或資金轉成其他穩定幣（流在圈內換手）。
  3. 圈內有內生槓桿：USDS／DAI（CDP，抵押加密資產鑄造）、USDe（合成，背後是現貨多＋永續空的基差交易）的增發來自**圈內槓桿／資金費率**，不是場外法幣。
  4. 價格可以在沒有新穩定幣的情況下靠槓桿上漲（此時更像 PVP）。
- **合理的代理指標**（仍是「環境」判讀，不是判決）：
  - 法幣型穩定幣（USDT＋USDC）30D 淨增發 ＞ 0 **且** BTC ETF 30D 淨流入 ＞ 0 → 「場外資金淨流入，偏 PVE 環境」
  - 兩者皆 ＜ 0 → 「場外資金淨流出，偏存量博弈（PVP）環境」
  - 方向分歧 → 「分歧／結構性輪動」，需看資金費率是否偏熱（槓桿驅動）。
- **過度詮釋（UI 與文件須避免）**：用單日數值下結論；把 Total 的變動全當成新資金；把 USDe 增長當成新錢；把資金流與當日價格做因果連結；直接在 UI 寫「現在是 PVP」。

### 2.2 為何拆三層
| 分類 | 主要用途 | 解讀意義 |
|---|---|---|
| USDT | 離岸 CEX 保證金、亞洲交易、Tron 支付 | 全球散戶／離岸交易需求代理；但混有支付用途 |
| USDC | 美國受監管、Coinbase、鏈上 DeFi、機構 | 美國／機構與鏈上資金代理；與 ETF 方向可互相印證 |
| Others（= Total − USDT − USDC） | USDe（合成）、USDS／DAI（CDP）、RLUSD、USDG、PYUSD 等 | 含大量**圈內槓桿型**供給，波動常反映資金費率與 DeFi 收益，不宜當場外資金 |

實測例（DATA_SOURCES，截至 2026-12-11 UTC，30 日曆日）：Total −$7.64B＝USDT −$3.55B＋USDC −$0.55B＋Others −$3.54B。Others 的貢獻幾乎與 USDT 相當，若只看 Total 會誤以為場外資金大幅撤出——這就是要拆的理由。
- 後續可選：Others 再拆「法幣型 Others」vs「CDP／合成型（USDe、USDS、DAI）」，需逐幣 `?stablecoin=<id>` 端點，**各幣 id 尚未驗證 → 待確認**，列為 v2。

### 2.3 UI 呈現
- 主圖：每日淨流量**堆疊長條**（USDT／USDC／Others，Others 用較淡色＋斜線紋理），疊一條 Total 30D 滾動線（右軸）。
- KPI 卡：Total 30D、**法幣型（USDT＋USDC）30D**（用於資金環境判讀的主數字）、Others 30D（灰字＋「含 CDP／合成，非場外資金」tooltip）。
- 「資金環境」小卡：ETF 30D 方向 × 法幣型穩定幣 30D 方向的 2×2 象限，文字用「偏 PVE 環境／偏 PVP 環境／分歧」，並標「代理指標，非判定」。
- 頁尾固定免責：「本頁為公開資料的整理與代理指標，非投資建議；資料可能延遲、修正或有誤，請自行查證。」

## 3. 選配健康度指標（推薦 3 個，皆已驗證）
| 指標 | 補強什麼 | 已知限制 |
|---|---|---|
| **BTC 價格疊圖**（預設開） | 對照資金流與價格：價漲＋ETF/穩定幣流入＝有錢撐；價漲＋流出＝可能槓桿或空頭回補 | Binance 為 BTCUSDT（≈USD）；最新日未收盤標 intraday；美國 IP 會 451 → CoinGecko 備援，兩者取樣時間不同 |
| **BTC 永續資金費率（年化）**（預設開） | 判斷漲勢是否槓桿驅動：無新穩定幣卻高費率 → 偏 PVP 槓桿互割；費率負＋流入 → 現貨主導 | 只看單一交易所單一合約；不同交易所費率不可混算；非 OI，無法看部位規模 |
| **DeFi 總 TVL**（預設收合） | 鏈上風險偏好、Others（CDP/合成）變動的背景 | TVL 以 USD 計價，會隨幣價機械性漲跌，**不是資金流**；方法論與重複計算屬 DeFiLlama 定義 |

## 4. 數學與邊界定義
- **時區**：所有「資料日」以來源原生日為準並在 UI 標明：ETF＝美東交易日；其他＝UTC 日。系統時間戳一律存 UTC ISO8601；UI 的「最後更新」顯示 Asia/Taipei（UTC+8）。ETF 與 UTC 日序列並列時依日期標籤對齊，註明「非精確同一時段」。
- **ETF 日淨流** `F_d` = Farside `Total`（US$m）；pending 列 `F_d = null`，不參與任何計算。
- **ETF 30D 滾動 — 採「近 30 個日曆日窗口內的交易日加總」**：
  `R30_ETF(D) = Σ F_d, d ∈ [D−29, D] 且 d 為 NYSE 交易日`，D 為最新 final 交易日（或圖上每個交易日）。
  - 差異：日曆日窗口約含 20–22 個交易日，與穩定幣 30D（日曆日）**同一時間跨度可並排比較**；「近 30 個交易日」約涵蓋 6 週（~42 個日曆日），數值會系統性偏大、且與穩定幣窗口不一致。選前者；tooltip 顯示窗口內實際交易日數 n。
  - 缺漏判定：用 NYSE 交易日曆（`exchange_calendars` 的 XNYS，版本鎖定）列出窗口內「應有交易日」；任何一日缺列或為 null → `R30 = null`，UI 顯示「資料不完整（缺 YYYY-MM-DD）」。**不補 0、不內插**。假日本來就不在應有清單中，不算缺漏。
- **穩定幣日淨流**：`ΔX_t = C_X(t) − C_X(t−1)`，X ∈ {Total, USDT, USDC}，皆取 `totalCirculatingUSD.peggedUSD`（同一欄位，避免 0.6% 價格調整差）。任一端點缺 → null。
- **Others 恆等式**：`C_O(t) = C_Total(t) − C_USDT(t) − C_USDC(t)`，故 `ΔTotal ≡ ΔUSDT + ΔUSDC + ΔOthers` 精確成立（單元測試驗證，容差 1e-6 USD）。
- **穩定幣 30D（日曆日）**：`R30_X(t) = Σ_{d=t−29..t} ΔX_d = C_X(t) − C_X(t−30)`；需 t 與 t−30 兩端皆有值，且中間無缺日，否則 null。
- **Provisional／pending**：穩定幣、FNG、TVL 的「當前 UTC 日」點與 Binance 未收盤 K 線標 `provisional`；KPI 主數字以**最新 final 日**為 as-of，provisional 值另以淡色／虛線呈現並標「暫定」。ETF pending 日在圖上留空並標「待公布」。
- **單位**：ETF 日值 US$m（1 位小數）；ETF 30D 與所有穩定幣數字 US$B（2 位小數，1B = 1,000m）；TVL US$B；費率以 %。正負號一律顯示（+/−）。
- **資金費率**：`r_daily(d) = mean(同源、funding_time 落在 UTC 日 d 的費率)`；結算間隔 h 由相鄰時間戳推得（預期 8h → 每日 3 筆），筆數 ≠ 24/h → 當日 null。年化（簡單、不複利）`APR = r_daily × (24/h) × 365`（8h 時即 ×3×365）。另顯示 7D 平均年化。
- **Freshness badge**（每個來源一顆；門檻待 Alex 確認）：
  | 來源 | 🟢 正常 | 🟡 延遲 | 🔴 過期 |
  |---|---|---|---|
  | ETF | 最新 final ≥ 前 1 個交易日 | = 前 2 個交易日 | 更舊 |
  | 穩定幣／FNG／TVL／價格 | 最新 final ≥ UTC 今天 −1 | = −2 | ≤ −3 |
  | 資金費率 | 最新一筆 ≤ 12h | 12–24h | ＞24h |
  另：本次抓取失敗 → badge 至少黃色並顯示「上次成功：<Asia/Taipei 時間>」。

## 5. 架構

### 5.1 方案比較與推薦
| 方案 | 優點 | 缺點 |
|---|---|---|
| (a) 純靜態 HTML/JS＋圖表庫 | 零 build、部署＝丟檔案、好懂 | 若計算也放 JS，測試與資料邏輯分散 |
| (b) Vite＋React | 元件化、生態完整 | 單頁 dashboard 殺雞用牛刀；node 依賴多＝供應鏈面大、維護成本高 |
| (c) Python build 產生靜態頁 | 抓取／計算／測試同一語言 | 若用模板產 HTML，互動與 dark mode 切換仍要寫 JS |

**推薦：(c)＋(a) 混合——Python 負責 fetch → validate → upsert → compute，輸出 `dashboard.json`；前端為純靜態 HTML/CSS/JS＋ECharts，只負責渲染。**
理由：所有易錯的金融計算集中在 Python、用 pytest 測一次；前端無 build、無 node_modules；Alex 有前端底子可直接改 UI。圖表選 **ECharts**（長條＋折線雙軸、堆疊、內建 dark theme、markArea 畫 FNG 區間），檔案**本地 vendored 並鎖版本**（不從 CDN 載入）。Lightweight Charts 較適合 K 線，堆疊長條較弱。

### 5.2 目錄結構
```
src/flowdash/
  http.py          # timeout／重試／退避／UA
  sources/         # farside.py, defillama_stables.py, fng.py, binance.py, okx.py, bybit.py, coingecko.py, defillama_tvl.py
  store.py         # 原子寫入、upsert、覆寫視窗、revisions.jsonl
  validate.py      # 結構與 sanity 檢查
  calendar.py      # NYSE 交易日
  compute.py       # 差分、Others、30D、資金費率聚合、freshness
  build.py         # 產生 site/data/dashboard.json、status.json
  cli.py           # backfill / update / build / doctor
data/              # 正規化歷史（只由腳本寫入）
site/              # index.html, app.js, styles.css, vendor/echarts.min.js, data/（產物）
tests/
  fixtures/synthetic/   # 檔名 TEST_FIXTURE_*，內容含 "_comment": "TEST DATA — not real market data"
  fixtures/recorded/    # 真實回應裁切片段，附 README 註明錄製時間與 URL
  test_*.py
scripts/daily_update.sh
```
`.gitignore` 需補：`logs/`、`site/data/status.json`（是否 commit `dashboard.json` 見 §7）。

### 5.3 指令（實作後寫回 AGENTS.md §2）
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # 依賴鎖版本（requests, beautifulsoup4, exchange_calendars, pytest）
python -m flowdash backfill --days 120
python -m flowdash update            # fetch → validate → upsert
python -m flowdash build             # compute → site/data/dashboard.json
pytest -q
python -m http.server 8000 -d site   # 本機預覽 http://localhost:8000
```

### 5.4 前端與 Dark Mode
- 版面：Header（標題、最後更新 Asia/Taipei、主題切換）→ KPI 列（ETF 最新日、ETF 30D、穩定幣法幣型 30D、Total 30D、FNG）→「資金環境」象限卡 → ETF 圖（日長條＋30D 線）→ 穩定幣堆疊圖 → FNG 折線（0–100 色帶）→ 健康度區（價格、資金費率、TVL）→ 頁尾（來源、freshness badges、免責）。響應式：≥1024px 雙欄、手機單欄。
- 主題三態：`system`（預設，跟隨 `prefers-color-scheme` 並監聽變更）／`light`／`dark`，存 `localStorage['theme']`；`<head>` 內聯小腳本先設 `data-theme` 避免閃爍；CSS variables 管色彩；切換時 ECharts `dispose` 後以對應主題重建。
- null 一律畫成斷點／空白並 tooltip 說明，不連線跨越。

### 5.5 每日更新 routine
`scripts/daily_update.sh`：`set -euo pipefail` → `flock` 防重入 → `update` → `build` → 依 exit code 決定通知；log 寫 `logs/YYYY-MM-DD.log`。
- 排程：每日 2 次，09:30 與 21:30 Asia/Taipei（01:30／13:30 UTC）。Farside 當日數據實際公布時間**待確認**，第二次執行用來接住延遲。
- 預設跑在 Alex 的 Mac（launchd，睡眠喚醒後補跑優於 cron）；失敗時 `osascript` 桌面通知＋寫 `status.json`（UI 顯示紅色橫幅）。**不允許靜默失敗**：任何來源失敗、historical_drift、sanity 失敗都要通知。
- 注意：若改用 GitHub Actions（美國 IP），Binance 會 451 → 自動落到 OKX/Bybit；且 Pages 公開與否需 Alex 決定。

## 6. 分階段實作與驗收（每階段結束跑 `pytest`，綠燈才往下）
| 階段 | 內容 | Definition of Done |
|---|---|---|
| P0 骨架 | 目錄、venv、鎖版本依賴、`.gitignore`、空測試 | `pytest` 可跑；`git status` 無 `.env`／logs |
| P1 HTTP＋解析器 | 各 source 解析成正規化列 | Farside 測試涵蓋：括號負數、千分位、`-`→null、排除 `Total` 列、全 `-` 列＝pending、新欄位（MSBT）依表頭對應、sum check；DeFiLlama／FNG／Binance／OKX／Bybit 各有 recorded fixture 測試；HTTP 重試／timeout 以 mock 測 |
| P2 儲存＋驗證 | upsert、覆寫視窗、revisions、原子寫入 | 同輸入跑兩次 byte-identical；視窗外差異不覆寫且產生 warning；不刪列；列數驟減時整批作廢 |
| P3 計算 | 差分、Others、30D、資金費率、freshness | 合成資料測：含假日／pending／缺日的 ETF 30D（缺日 → null）、Others 恆等式、30D = C(t)−C(t−30)、費率筆數不足 → null、年化 ×3×365、各 badge 門檻邊界 |
| P4 真實回補 | `backfill --days 120` | ETF 2026-12-10 = −40.8、12-09 = +177.1；穩定幣 30D 與 DATA_SOURCES 實測值差異可解釋（修正／provisional）；90D 內 ETF ≈64 交易日、穩定幣 90 日連續；結果寫入報告 |
| P5 前端 | 頁面、圖表、主題、免責 | 375px 與 1440px 版面正常；主題三態切換並重新整理後保留、無閃爍；null 顯示為斷點；所有數字標單位與資料日；console 無錯誤 |
| P6 routine | 腳本、排程、通知 | 模擬斷網／錯誤 URL → exit ≠ 0、收到通知、UI 紅色橫幅；重複觸發被 flock 擋下；連跑兩次資料不變 |
| P7 文件 | 更新 AGENTS.md 指令、README、DATA_SOURCES 補充 | 新人照 README 可在 10 分鐘內本機預覽 |

### 安全檢查清單（每個 PR／階段結束確認）
- [ ] 只呼叫 §1.1 列出的公開 GET 端點；無任何 POST、下單、轉帳、簽章程式碼
- [ ] repo 內無 API key／secret／私鑰／助記詞；`.env` 在 `.gitignore`（目前已有）；本專案**不需要任何金鑰**
- [ ] 不安裝交易所 SDK（避免誤用下單功能），直接用 `requests` 打公開端點
- [ ] 依賴鎖版本；ECharts 本地 vendored，不載入第三方 CDN／追蹤碼
- [ ] 請求有 timeout／退避，每日 ≤2 次，遵守來源使用條款
- [ ] fixture 皆標明 TEST DATA；UI 不出現虛構數字
- [ ] 缺漏顯示為 null＋提示，無補 0／內插；log 不含個資
- [ ] 不 `git push --force`、不對外發佈（部署需 Alex 同意）

## 7. 開放決策（附預設建議）
| # | 待確認事項 | 預設建議 |
|---|---|---|
| 1 | ETF 30D 定義 | 近 30 日曆日內交易日加總；tooltip 附 n |
| 2 | 歷史保留長度 | 存全部可得歷史（檔案仍小），圖表預設顯示 90D，可切 30D/90D/180D |
| 3 | 漲跌顏色 | 預設加密圈慣例（綠＝流入、紅＝流出）；提供「台股慣例（紅漲綠跌）」切換？ |
| 4 | 執行位置 | 本機 Mac launchd；不公開部署 |
| 5 | 通知管道 | macOS 桌面通知＋UI 橫幅；若要手機推播（Telegram 等）需 token → 放環境變數，另議 |
| 6 | 是否 commit `site/data/dashboard.json` | 不 commit（可由 `data/` 重建）；`data/*.json` 要 commit |
| 7 | Freshness 門檻、ETF sum check 容差 0.2、穩定幣異常門檻 2% | 依 §1.5／§4 表格，上線兩週後檢討 |
| 8 | 健康度指標 | 價格＋資金費率預設開，TVL 預設收合；BTC Dominance 不放 |
| 9 | Others 再拆（CDP／合成 vs 法幣型） | v2 再做，需先驗證各幣 DeFiLlama id |
| 10 | 執行時間 | 09:30／21:30 Asia/Taipei；Farside 公布時間待確認後微調 |
