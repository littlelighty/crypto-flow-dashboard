# PLAN.md — Crypto Capital Flow & Market Health Dashboard

> 狀態：修訂版 v2，已整合 PLAN_REVIEW.md 審查，Alex 已核准，§7 採預設建議（本次實作範圍見 §6.1）。撰寫日：2026-12-12（Asia/Taipei）。
> 數字與端點以 DATA_SOURCES.md（§1–§6 實測）為準；標「待確認」者實作時以 recorded fixture 或官方文件補驗。審查採納對照見 §8。

## 0. v1 範圍
- 核心：BTC 現貨 ETF 日淨流（Farside）、法幣型穩定幣流量（USDT／USDC／Others）、恐懼貪婪指數，皆含 30D 滾動值，每日更新。
- 健康度 2 項：BTC 價格疊圖、BTC 永續資金費率（皆 Binance 主、Bybit 備援）。
- 延後 v2：DeFi TVL、台股紅漲綠跌、30D／180D 切換、Others 再拆、`revisions.jsonl`、`doctor` 子命令、第三家交易所、CoinGecko。
- 主題僅 light／dark 兩態（首次讀 `prefers-color-scheme`）；畫面固定 90D。

## 1. 資料來源、Schema、冪等更新與回補

### 1.1 採用來源（皆免金鑰、唯讀 GET）
| 資料 | 主來源 | 備援 | 關鍵怪癖（實測） |
|---|---|---|---|
| BTC ETF 日淨流 | Farside `bitcoin-etf-flow-all-data/`（HTML） | 無自動備援；Bitbo 僅人工核對 | 單位 US$m；`(x)`＝負、`-`＝無資料、千分位；`Total` 為摘要列須排除；最新日全 `-` 且 Total 顯示 `0.0`＝未公布，不是 0；週末與美股假日無列；欄位會新增（如 MSBT）→ 以表頭對應 |
| 穩定幣流通量 | DeFiLlama `stablecoincharts/all`、`?stablecoin=1`（USDT）、`?stablecoin=2`（USDC） | 無 | 存量非流量，淨流需差分；最新點為即時快照；偶有回溯修正與新資產納入；**三端點為單一原子任務** |
| 恐懼貪婪 | Alternative.me `fng/?limit=130` | 無 | `value` 為字串；最新一筆於 `time_until_update` 後可能改變 |
| BTC 價格 | Binance `klines?symbol=BTCUSDT&interval=1d` | Bybit `v5/market/kline?category=linear&symbol=BTCUSDT&interval=D`（UTC 對齊，實測 200 筆） | Binance 美國 IP 回 451；最新 K 未收盤；Bybit 為**永續**價，與現貨有基差（§3） |
| BTC 永續資金費率 | Binance `fapi/v1/fundingRate?symbol=BTCUSDT` | Bybit `v5/market/funding/history?category=linear&symbol=BTCUSDT`（單次 200 筆≈67 天，**需分頁**，參數待確認） | 每 8h 一筆；`fundingTime` 實測帶 0–4 ms 偏移 |

不採用：SoSoValue（403）、Coinglass API（500）、Binance OI 歷史（僅 30 筆）、BTC Dominance（無 90D 歷史）、CoinGecko（v1 不用：無 `open`、日點語意與 Binance 不同、有 429）、OKX（日 K 非 UTC 對齊，v1 不用）。

### 1.2 儲存格式：`data/*.json`（每來源一檔，git 可 diff）
共通外層：
```json
{ "schema_version": 1, "source": "farside", "source_url": "...", "unit": "USD_m",
  "date_basis": "US/Eastern trading day", "rows": [ ...依主鍵遞增、主鍵唯一... ] }
```
| 檔案 | rows 欄位 |
|---|---|
| `data/etf_flows.json` | `date`、`status`（`final`／`partial`／`pending`）、`total_usd_m`（number\|null；非 final 一律 null）、`by_fund`（{基金: number\|null}）、`sum_check_diff`、`fetched_utc` |
| `data/stablecoins.json` | `date`（UTC）、`status`（`final`／`provisional`）、`total_circ_usd`、`usdt_circ_usd`、`usdc_circ_usd`、`fetched_utc` |
| `data/fng.json` | `date`（UTC）、`status`、`value`（int）、`classification`、`fetched_utc` |
| `data/btc_price.json` | `date`（UTC）、`status`（`final`／`provisional`）、`open`、`close`、`source`（`binance`／`bybit`） |
| `data/funding.json` | `funding_time_utc`（已對齊整點，主鍵）、`rate`、`interval_h`、`source`（`binance`／`bybit`） |

- 原則：**只存來源正規化值**；淨流量、Others、30D、年化等衍生值由 compute 產生到 `site/data/dashboard.json`，不回寫 `data/`。
- 執行期中繼資料（`last_success_utc`、本次失敗來源、口徑跳變與 final 修正摘要）**只寫 `site/data/status.json`**（gitignored），使 `data/*.json` 同輸入 byte-identical。
- `data/snapshots/`：口徑跳變時的自動備份（§1.3）。

### 1.3 Upsert、覆寫窗與修正規則
- 寫入：讀舊檔 → 合併 → 依主鍵排序 → 寫暫存檔 → `os.replace`；JSON 以 `allow_nan=False`、key 排序寫出。
- 冪等：同回應重跑 byte-identical；`fetched_utc` 僅在該列值變動時更新。
- 已定稿列的覆寫窗。未定稿的每日列可在窗外更新或升級。
  | 來源 | 窗口 |
  |---|---|
  | ETF | 最近 10 個交易日列 |
  | FNG／BTC 價格 | 最近 2／3 個日曆日 |
  | 資金費率 | 最近 72 小時（以完整 UTC 日為單位換源） |
  | 穩定幣 | 每次取完整序列、逐日比對（不限 7 日，見下） |
- **final 列的差異**：
  - ETF、FNG、價格、資金費率的同源差異在窗內覆寫，寫入 `status.json` 修正摘要。窗外保留已定稿資料並記錄 `historical_drift`。容差為 ETF 0.05 US$m、價格 0.01%，FNG 與費率比較實際值。Bybit 價格備援保留 Binance 已定稿列，跨源差異免記 `historical_drift`。
  - 穩定幣：任一 **final 日**差異超過 `max($1M, 0.01%)`（預設門檻，待確認）即判定**口徑跳變**，**禁止局部覆寫**（審查 🔴#2：局部覆寫會在交界製造假流入）。預設 **B**：自動備份舊檔至 `data/snapshots/<日期>/`，整段一致替換，寫入 diff 摘要並通知；備選 **A**：中止寫入並通知，待人工執行 `flowdash reconcile stablecoins`（見 §7 #1）。
  - 穩定幣僅 provisional 日差異 → 直接覆寫，不屬口徑跳變。
- 永不刪列；缺列依 §1.5 覆蓋檢查。

### 1.4 回補 `backfill --days 130`
- 130 日曆日 ＝ 90D 顯示 ＋ 30D 暖機 ＋ 10 日緩衝（涵蓋 provisional、週末與連假）。原 120 天在 provisional 佔位下會讓圖表最早一天的 30D 為 null，故加長。
- 全歷史端點（Farside all-data、DeFiLlama）全抓後存全部（§7 #7）；FNG `limit=130`（實測可用）；Binance klines `limit=130`（待確認，P1 驗證）；Bybit 日 K `limit=200`（實測）足夠。
- 資金費率：Binance 以 `startTime` 分段；Bybit 分頁（上限頁數與參數待確認），每次間隔 0.5 s。
- 換源以完整 UTC 日為單位，回補結果不混源。

### 1.5 驗證、失敗降級與請求政策
- **Farside 結構**：表頭以名稱對應（Date、各基金、Total）；日期列以白名單 regex `^\d{1,2}\s+[A-Za-z]{3}\s+\d{4}$` 篩選；其餘列若不在已知摘要集合（實測目前只見 `Total`；審查提及的 Average／Maximum／Minimum 待確認）→ 告警並提示可能改版。數值：`(x)`→負、`-`→null、去千分位。
- **ETF sanity**：`|Total − Σ非 null 基金| ≤ max(0.2, 0.05 × n + 0.05)`（n ＝ 非 null 基金數，對應各欄四捨五入至 0.1；P1 實測校正）。失敗 → `sum_check_failed` 告警，仍以 Total 為準、不改值。
- **穩定幣原子與不變量**：三端點任一失敗 → 整個 stablecoins 中止、不寫入；寫入前檢查 `C_USDT + C_USDC ≤ C_Total`（即 Others ≥ 0），違反則拒寫並報錯。
- **穩定幣異常（分層，門檻為預設、待確認）**：`|ΔTotal| > max($2B, 1% × Total)` 或 `|ΔOthers| > max($500M, 3% × Others)` 或 `|ΔUSDT|`、`|ΔUSDC|` 任一 > 該幣流通量 1% → `anomaly`：UI 註記，不刪不改。（審查原第三條件「ΔUSDT／ΔUSDC 比值」語意不明，改依幣別判斷。）
- **覆蓋檢查**（取代「少 >20% 作廢」）：全歷史端點（Farside、DeFiLlama）要求回應涵蓋既有檔案中所有覆寫窗內 final 日（100%），且列數不少於既有列數；限量端點（FNG、Binance、Bybit）要求回應覆蓋到「今天 − 覆寫窗」且筆數足以涵蓋所需區間。不符 → 該來源本次作廢、不寫入。
- **失敗隔離**：各來源獨立；失敗者保留上次資料、badge 轉黃／紅、`status.json` 記錄、exit code ≠ 0、通知。
- **備援**：主來源 HTTP 451／403／404 → 立即切換；5xx、逾時、408、429 → 退避重試 3 次（2s／4s／8s）後切換。換源以完整 UTC 日為單位，同日不混源（湊不齊 3 筆同源 → 當日 null）。
- **HTTP**：timeout 20 s；UA `crypto-flow-dashboard/0.1 (personal, read-only)`（DATA_SOURCES §6 已實測 Farside 200）；不帶 Cookie、金鑰；只發 GET；每來源每次執行成功請求最多一次（分頁、分段除外）。

## 2. 穩定幣：拆 USDT／USDC／Others（三層呈現）

### 2.1 PVP 還是 PVE：誠實定位
- 穩定幣增發／銷毀**無法直接判定 PVP／PVE**：(1) 增發 ≠ 進場（預先鑄造、庫存、支付）；(2) 銷毀 ≠ 離場（套利贖回、換成其他穩定幣）；(3) USDS／DAI（CDP）與 USDe（合成，現貨多＋永續空的基差）的增發來自**圈內槓桿**；(4) 價格可在無新穩定幣下靠槓桿上漲。
- 合理代理（環境判讀，非判決）：見 §2.3 的「雙通道」四態。
- UI 與文件**禁止**：用單日數值下結論；把 Total 變動全當新資金；把 USDe 增長當新錢；把資金流與當日價格做因果連結；在 UI 寫「現在是 PVP」。

### 2.2 為何拆三層
| 分類 | 主要用途 | 解讀意義 |
|---|---|---|
| USDT | 離岸 CEX 保證金、亞洲交易、Tron 支付 | 全球散戶／離岸交易需求代理；但混有支付用途 |
| USDC | 美國受監管、Coinbase、鏈上 DeFi、機構 | 美國／機構與鏈上資金代理；與 ETF 方向可互相印證 |
| Others（＝Total − USDT − USDC） | USDe、USDS／DAI、RLUSD、USDG、PYUSD 等 | 含大量**圈內槓桿型**供給，不宜當場外資金 |

實測例（DATA_SOURCES，截至 2026-12-11 UTC，30 日曆日）：Total −$7.64B＝USDT −$3.55B＋USDC −$0.55B＋Others −$3.54B。若只看 Total 會誤判場外資金大幅撤出。

### 2.3 UI 呈現
- 主圖：每日淨流**堆疊長條**（US$m；USDT／USDC／Others，Others 淡色＋斜線），疊 Total 30D 線（US$B，右軸）；雙軸單位明標。
- KPI 卡：Total 30D、**法幣型（USDT＋USDC）30D**（判讀主數字）、Others 30D（灰字＋「含 CDP／合成，非場外資金」）。
- **「雙通道資金流向（ETF × 法幣型穩定幣 30D）」卡**：顯示兩通道 30D（US$B）與各自精確區間（例：`ETF 30D 11/11–12/10，n=20 交易日`、`穩定幣 30D 11/11–12/10 UTC`）。四態：任一通道 |x| ≤ $0.5B → 「中性（近零）」（±$0.5B 為預設、待確認）；同為正 → 「雙通道淨流入」；同為負 → 「雙通道淨流出」；異號 → 「通道分歧」。附 `?` 說明卡：PVP／PVE 框架、基差套利（現貨 ETF 多＋CME 期貨空）、直接法幣通道（交易所電匯）與企業買幣（如 Strategy）不在此兩通道內。卡上標「代理指標，非判定」。
- 頁尾免責：「本頁為公開資料的整理與代理指標，非投資建議；資料可能延遲、修正或有誤，請自行查證。」

## 3. 健康度指標（v1 兩項）
| 指標 | 補強什麼 | 已知限制 |
|---|---|---|
| **BTC 價格疊圖**（預設開） | 對照資金流與價格：價漲＋流入＝有錢撐；價漲＋流出＝可能槓桿或空頭回補 | 主為 Binance 現貨 BTCUSDT；備援 Bybit 為**永續**價，與現貨有基差，切換會小幅跳動 → `source` 欄標示、以完整日換源；若基差影響顯著，改用 Bybit spot（待確認）；最新日 provisional |
| **BTC 永續資金費率（年化）**（預設開） | 判斷漲勢是否槓桿驅動：無新穩定幣卻高費率 → 偏槓桿互割；費率負＋流入 → 現貨主導 | 僅單一合約；不同交易所不混算；非 OI，無部位規模 |

DeFi TVL 延後 v2：它以 USD 計價、隨幣價機械性漲跌，不是資金流。

## 4. 數學與邊界定義
- **時區**：各來源原生日為準並於 UI 標明：ETF＝美東交易日；其他＝UTC 日。系統時間戳存 UTC ISO8601；UI 的「最後更新」顯示 Asia/Taipei。ETF 與 UTC 日序列並列時依日期標籤對齊，註明「非精確同一時段」。
- **ETF 每日狀態**（D 為美東交易日；時間門檻以 ET 判斷）：
  - `pending`：所有基金皆 `-`（Total 顯示 0.0）→ null。
  - `partial`：抓取時間早於 **D+1 01:00 ET**，且關鍵基金（IBIT、FBTC、GBTC）任一仍為 `-` → `total` 為 null，圖上淡色「更新中」。「IBIT 最晚公布（約 22:00–00:30 ET）」為審查推測，待 P1 實測。
  - `final`：抓取時間 ≥ D+1 01:00 ET 且 Total 有值。個別基金仍為 `-` 者記 null，不影響 Total。
  - 換算：D+1 01:00 ET 對應 Asia/Taipei 13:00（夏令 EDT）或 14:00（冬令 EST）；程式以 ET 判斷，不寫死台北時刻。
- **ETF 日淨流** `F_d = Total`（US$m）；非 final 不參與任何計算。
- **交易日曆**：`src/flowdash/nyse_holidays.json`（2024–2030 NYSE 休市日，逐年以官方公告核對，待確認）＋ `nyse_extra_closures.json`（突發休市覆寫，例如 2025-01-09 國喪先例）。以 Farside 749 列交叉測試：列出之日必為交易日；非假日之平日應皆有列，例外逐一說明。不引入 `exchange_calendars`／pandas。
- **ETF 30D（日曆日窗口、交易日加總）**：`R30_ETF(D) = Σ F_d, d ∈ [D−29, D] 且 d 為交易日`。窗內應有交易日缺列或為非 final → null，UI 顯示「資料不完整（缺 YYYY-MM-DD）」。不補 0、不內插。tooltip 顯示窗內交易日數 n。與穩定幣 30D 採同一日曆日窗口。
- **穩定幣日淨流** `ΔX_t = C_X(t) − C_X(t−1)`，X ∈ {Total, USDT, USDC}，皆取 `totalCirculatingUSD.peggedUSD`；任一端點缺 → null。
- **Others 恆等式**：`C_O = C_Total − C_USDT − C_USDC`，故 `ΔTotal ≡ ΔUSDT + ΔUSDC + ΔOthers`。計算以 `Decimal` 進行，容差 **1e-2 USD**（float64 在 2.8×10¹¹ 量級的 1 ULP 約 6×10⁻⁵ USD，1e-6 不可行）。
- **穩定幣 30D**：`R30_X(t) = C_X(t) − C_X(t−30)`；兩端皆需有值且中間無缺日，否則 null。
- **資金費率**：時間戳對齊最近整點（容忍 ±60 s，超出報異常）。`interval_h` 為對齊後的相鄰整點差，限 1、2、4、8 小時，其餘間隔記為 null 並報異常。日費率 `r_daily = Σ rate`（同源、同 UTC 日、間隔加總 = 24h；否則當日 null，不補）；年化（簡單、不複利）`APR = r_daily × 365`。另顯示 7D 平均 APR（僅取有效日）。
- **狀態（UTC 日 D 的列）**：穩定幣、價格：`fetched_utc ≥ D+1 00:00 UTC + 結算緩衝`（預設 1 小時，待確認）才升為 `final`，否則 `provisional`；過期也不自動升格。FNG：取得即 `final`（與 DATA_SOURCES §3「最新值於 time_until_update 後改變」有張力，P1 實測後定案，§7 #10）。
- **單位**：單日流量一律 US$m（不足 US$1B 時亦然）；30D 與流通量 US$B（2 位小數）；ETF 單日 1 位小數；費率 %；正負號一律顯示。
- **Freshness**（每來源一顆，門檻見 §7 #9）：
  | 來源 | 🟢 正常 | 🟡 延遲 | 🔴 過期 |
  |---|---|---|---|
  | ETF | 最新 final ≥ 應到日 E | = E 的前一個交易日 | 更舊 |
  | 穩定幣／FNG／價格（以最新列日期） | ≥ UTC 今天 −1 | = −2 | ≤ −3 |
  | 資金費率 | 最新一筆 ≤ 12h | 12–24h | ＞24h |

  E ＝ 最近一個滿足「D+1 01:00 ET ≤ 現在（ET 時鐘）」的交易日 D。本次抓取失敗 → 至少黃色，並顯示「上次成功：<Asia/Taipei 時間>」。

## 5. 架構

### 5.1 方案與推薦
推薦 (c)＋(a) 混合：Python 負責 fetch → validate → upsert → compute，輸出 `dashboard.json`；前端為純靜態 HTML／CSS／JS＋ECharts，只負責渲染。理由：易錯的金融計算集中於 Python 並以 pytest 覆蓋；前端無 build、無 node_modules，Alex 可直接改 UI。圖表選 ECharts（雙軸、堆疊、markArea），**本地 vendored**。未採用 Vite＋React（單頁用不到、依賴面大）與純 JS 計算（測試分散）。

### 5.2 目錄結構
```
src/flowdash/
  http.py              # timeout／重試／退避／UA／451 快速失敗
  sources/             # farside.py, defillama_stables.py, fng.py, binance.py, bybit.py
  store.py             # 原子寫入、upsert、覆寫窗、口徑跳變備份、status.json
  validate.py          # 結構、sanity、不變量、覆蓋檢查、異常分層
  calendar.py          # 讀取內建 NYSE 休市表＋覆寫檔
  nyse_holidays.json, nyse_extra_closures.json
  compute.py           # 差分、Others、30D、費率聚合、freshness
  build.py             # 產生 site/data/dashboard.json
  lock.py              # fcntl 防重入
  cli.py               # backfill / update / build / reconcile（A 方案才需要）
data/                  # 正規化歷史（只由腳本寫入）；snapshots/ 為口徑跳變備份
site/                  # index.html, app.js, styles.css, theme-init.js, vendor/echarts.min.js, data/（產物）
tests/
  fixtures/synthetic/  # 檔名 TEST_FIXTURE_*，內容含 "_comment": "TEST DATA — not real market data"
  fixtures/recorded/   # 真實回應裁切片段，附 README（錄製時間與 URL）
  test_*.py
scripts/daily_update.sh
```
`.gitignore` 需補：`logs/`、`site/data/status.json`、`site/data/dashboard.json`、`data/snapshots/`（預設不 commit，見 §7 #4）。

### 5.3 指令（實作後寫回 AGENTS.md §2）
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.lock   # pip-compile 完整鎖定（含遞移依賴）
.venv/bin/python -m flowdash backfill --days 130
.venv/bin/python -m flowdash update      # fetch → validate → upsert
.venv/bin/python -m flowdash build       # compute → site/data/dashboard.json
.venv/bin/pytest -q
.venv/bin/python -m http.server 8000 --bind 127.0.0.1 -d site   # 只綁本機
```
BeautifulSoup 指定 `html.parser`（免裝 lxml）。

### 5.4 前端與主題
- 版面：Header（標題、最後更新 Asia/Taipei、主題切換）→ KPI 列（ETF 最新 final 日、ETF 30D、法幣型 30D、Total 30D、FNG）→ 雙通道卡 → ETF 圖（日長條＋30D 線）→ 穩定幣堆疊圖 → FNG（0–100 色帶）→ 健康度（價格、資金費率）→ 頁尾（來源、freshness badges、免責）。固定 90D。≥1024px 雙欄，手機單欄。
- 主題 v1 兩態 light／dark：首次讀 `prefers-color-scheme`，切換存 `localStorage['theme']`。`site/theme-init.js` 以外部同步腳本先設 `data-theme`（無閃爍，且不需 inline script）；切換時 ECharts 以對應主題重建。
- **安全**：外部資料一律以 `textContent` 寫入，禁止 `innerHTML`；加嚴格 CSP `<meta>`：`default-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'`（style 策略於 P5 依 ECharts 需求定案，待確認）。
- ECharts 版本、來源 URL、SHA-256 記於 README。
- null 畫為斷點、不跨線連接；tooltip 說明原因（pending／partial／缺日）。

### 5.5 每日更新 routine
- `scripts/daily_update.sh`：`set -uo pipefail`（不用 `-e`），以 `.venv/bin/python` 絕對路徑呼叫：
  ```bash
  update_rc=0; "$PY" -m flowdash update || update_rc=$?
  build_rc=0;  "$PY" -m flowdash build  || build_rc=$?
  ```
  無論 update 是否部分失敗都執行 build；依兩個 rc 發通知；任一非 0 則 exit 非 0。
- 防重入：`flowdash` 內以 `fcntl.flock` 非阻塞取鎖，取不到即記錄並退出（macOS 無 `flock` 指令）。
- 網路就緒：喚醒後先以 DNS 解析檢查（最長 30 秒）再抓取；此檢查不發 HTTP 請求。
- 排程（launchd）：每日 **13:30** 與 **22:00** Asia/Taipei。13:30 可能落在美東 partial 窗（依 DST 而定），22:00 為主要 finalize 時點；兩次狀態皆由 §4 規則決定。
- 通知：`osascript` 桌面通知（約 5 秒消失，故 UI 紅色橫幅與 `status.json` 為持久記錄）。sanity、anomaly、historical_drift（僅 final→final）、口徑跳變皆通知，不允許靜默失敗。
- log：`logs/YYYY-MM-DD.log`，保留 30 天。

## 6. 分階段實作與驗收（每階段結束跑 `pytest`，綠燈才往下）
| 階段 | 內容 | Definition of Done |
|---|---|---|
| P0 骨架 | 目錄、venv、`requirements.lock`、`.gitignore`、空測試 | `pytest` 可跑；`git status` 無 `.env`、logs、status.json |
| P1 HTTP＋解析器 | 五來源解析為正規化列；Farside 白名單 regex、括號負數、千分位、`-`、全 `-`＝pending、MSBT 依表頭對應、sum check；Binance／Bybit／DeFiLlama／FNG 以**真實錄製** fixture 測試；HTTP 重試與 451 快速失敗以 mock 測；實測 IBIT 公布時間；NYSE 假日表以 Farside 749 列交叉測試 | 全綠；交叉測試與實測結果記入 DATA_SOURCES（新增段落） |
| P2 儲存＋驗證 | atomic upsert、覆寫窗、final 規則、穩定幣原子／不變量／異常分層、口徑跳變（B 方案）、覆蓋檢查、status.json | 同輸入跑兩次 byte-identical；窗內 final 差異覆寫並通知；窗外僅警告不覆寫；口徑跳變產生備份並整段重寫；Others＜0 拒寫；partial 不進 total |
| P3 計算 | 交易日曆、ETF 30D、partial 時間閘門（含 DST 前後）、穩定幣差分與 30D、Others 恆等式（Decimal、1e-2）、費率聚合與年化、freshness | 合成資料（TEST_FIXTURE）測：假日／pending／缺日 → 30D null；30D＝C(t)−C(t−30)；費率間隔加總不足 24h → null；年化 ×365；各 badge 門檻邊界 |
| P4 真實回補 | `backfill --days 130` | ETF 2026-12-10 ＝ −40.8、12-09 ＝ +177.1；穩定幣 30D 與 DATA_SOURCES 實測差異可解釋（provisional／修正）；90D 內 ETF ≈64 交易日、穩定幣 90 日連續；結果寫入報告 |
| P5 前端 | 頁面、ECharts、雙通道卡、主題兩態、CSP、免責 | 375px 與 1440px 版面正常；主題切換重整後保留、無閃爍；null 為斷點；`innerHTML` 搜尋為零；`dashboard.json` 契約測試（欄位完整、無 NaN）通過；console 無錯誤 |
| P6 routine | `daily_update.sh`、launchd、fcntl 鎖、就緒檢查、通知 | 模擬斷網／錯誤 URL → update exit ≠ 0、build 仍執行、收到通知、UI 紅條；重複觸發被鎖擋下；連跑兩次 `data/` 不變 |
| P7 文件 | README（vendored ECharts 版本與 SHA-256、預覽指令）、AGENTS.md §2 指令 | 新人照 README 10 分鐘內本機預覽 |

### 6.1 本次實作執行方式

- P0–P3 依序驗證離線骨架、錄製回應解析、原子儲存與計算；P1 從單次錄製確認欄位及狀態，有待多時點觀測的公布時間列入資料來源紀錄。
- P5 以本機靜態頁面搭配離線產物驗證 375px／1440px、主題持久化、CSP 與資料缺漏。P6 實作每日腳本與 fcntl 鎖，排程由 Linux box 管理，通知寫入 log 與 status.json；僅 macOS 有 osascript 時加發桌面通知。P7 更新操作文件。
- P4 真實回補由 Alex 另行執行。本次以錄製與合成資料測試，HTTP 一律使用 mock，最後執行完整 pytest。

### 6.2 Antigravity 程式碼審查修正

1. 設定 `src/` 套件及日曆資源，移除根目錄符號連結。以本機套件離線安裝 editable，並驗證任意工作目錄的 CLI、乾淨排程環境及 update／build 的成功與失敗退出碼。
2. 允許窗外未定稿列更新及升級，保護已定稿列。驗證價格請求筆數、Bybit 備援與 Binance 定稿資料共存，以及費率日更與 72 小時覆寫窗對齊。驗收時保留同源歷史差異警告。
3. 驗證費率間隔白名單及 ETF 美東時間閘門。覆蓋 16 小時間隔、4→8 小時切換、無基金明細卻有非零 Total，以及未到閘門時 ETF 日流量與 30D 留白的情境。
4. 驗證 ETF 長條圖圖例與負值配色，以及不合法來源 URL 的純文字呈現。逐段執行相關離線測試，最後執行 `.venv/bin/pytest -q`，核對歷史資料與 ECharts 檔案的雜湊，並在 `CODE_REVIEW.md` 記錄結果及延後項目。
5. 補齊審查列出的既有邊界測試，涵蓋穩定幣資料覆蓋與備份、FNG 覆寫及均值、日曆範圍、HTTP 失敗分支與日 K 分頁。

### 安全檢查清單（每個 PR／階段結束確認）
- [ ] 只呼叫 §1.1 列出的公開 GET 端點；無 POST、下單、轉帳、簽章程式碼
- [ ] repo 無 API key、secret、私鑰、助記詞；`.env` 在 `.gitignore`；本專案不需任何金鑰
- [ ] 不安裝交易所 SDK，直接以 `requests` 打公開端點
- [ ] `requirements.lock` 含遞移依賴；ECharts 本地 vendored（版本＋SHA-256），無第三方 CDN、追蹤碼
- [ ] 請求有 timeout、退避與 451 快速失敗；每日執行 ≤ 2 次
- [ ] fixture 分 synthetic（標 TEST DATA）與 recorded（附錄製時間與 URL）；UI 不出現虛構數字
- [ ] 缺漏顯示 null＋提示，無補 0、無內插；`dashboard.json` 無 NaN
- [ ] 預覽只綁 127.0.0.1；前端無 `innerHTML`；CSP 已設
- [ ] log、status.json 不含個資；不 `git push --force`；不對外發佈（部署需 Alex 同意）

## 7. 開放決策（附預設建議）
| # | 待 Alex 決定 | 預設建議 |
|---|---|---|
| 1 | 穩定幣口徑跳變處理：A（中止＋人工 `reconcile`）或 B（自動備份後整段一致覆寫） | **B**：自動備份至 `data/snapshots/`、整段覆寫並通知，確保差分不跨口徑相減 |
| 2 | 「資金環境」卡改名與中性區間 | 改為「雙通道資金流向（ETF × 法幣型穩定幣 30D）」，中性 ±$0.5B；PVP／PVE 框架與限制移入 `?` 說明卡 |
| 3 | ETF partial（如 IBIT 未出數）的呈現 | 該日 total 不計入；KPI 維持最新 final 日；圖上淡色「更新中」 |
| 4 | `data/` 與 git 工作區 | 不自動 commit；Alex 定期審查 diff 後手動 commit `data/*.json`；`site/data/`（含 status.json、dashboard.json）與 `data/snapshots/` 不 commit |
| 5 | 排程時間與通知管道 | 13:30／22:00 Asia/Taipei；macOS 桌面通知＋UI 紅條；Telegram 等推播列 v2（需 token，走環境變數） |
| 6 | v1 精簡範圍 | 採審查：砍 TVL、資金費率 Binance＋Bybit、無 revisions／doctor、兩態主題、固定 90D；台股配色、30D／180D 切換、Others 再拆列 v2 |
| 7 | 歷史保留長度 | 存全部可得歷史（檔案仍小），UI 固定 90D |
| 8 | 執行位置與公開性 | Mac launchd；不公開部署（任何部署另行同意） |
| 9 | 門檻值：freshness、ETF sum check 容差、穩定幣異常與口徑跳變門檻、drift 容差、結算緩衝 1 小時 | 依 §1.5、§4 數值；上線兩週後檢討 |
| 10 | FNG 是否「取得即 final」 | 採「取得即 final」；與 DATA_SOURCES §3 怪癖有張力，P1 實測後定案 |
| 11 | 價格備援為 Bybit 永續（linear）或現貨（spot） | 先用已驗證的 linear；基差造成明顯不連續時改 spot（待確認） |
| 12 | Others 再拆（CDP／合成 vs 法幣型） | v2；需先逐幣驗證 DeFiLlama id |

## 8. 計畫審查採納紀錄
| 審查項目 | 結論 | PLAN 改動章節 | 理由 |
|---|---|---|---|
| 🔴1 Farside partial 誤判 final | 採納 | §4、§6 P3 | 半更新日的 Total 只加已公布欄位，會被誤標 final；以 ET 時間閘門處理 |
| 🔴2 穩定幣覆寫窗製造假流入 | 採納（B 預設，A 待決） | §1.3、§7 #1 | 存量序列跨口徑相減會產生假尖峰；禁止局部覆寫 |
| 🔴3 異常門檻過寬、三端點非原子 | 採納（第三條件改依幣別，待確認） | §1.5、§6 P2 | 2% 門檻永遠漏接 Others 重分類；加 Others≥0 不變量與原子任務 |
| 🔴4 費率毫秒偏移、備援單次不足 | 採納 | §1.1、§1.2、§1.4、§4 | 先對齊整點；日費率改為同源且間隔加總 24h 的 Σ；備援分頁 |
| 🔴5 CoinGecko 備援三衝突 | 採納（移除 CoinGecko） | §1.1、§1.4、§3 | 缺 open、日點語意不同、429；改用 Bybit 日 K（UTC 對齊，已實測） |
| 🔴6 macOS 無 flock、set -e 靜默失敗 | 採納 | §5.5 | 改 fcntl；update 失敗仍 build 與通知 |
| 🔴7 float 容差與非法 NaN | 採納 | §4、§5.2 | Decimal、1e-2 容差、`allow_nan=False` |
| 🔴8 backfill off-by-one、final 規則 | 部分採納（FNG 待確認） | §1.4、§4、§7 #10 | 改 130 天；final 升級規則明確化；FNG 與 DATA_SOURCES §3 有張力，待實測 |
| 🔴9 列數 20% 規則矛盾、last_success 破壞冪等 | 採納 | §1.2、§1.5 | 改覆蓋檢查；中繼資料移至 status.json |
| 🟡1 ETF 休市、freshness 時區、週末錯位 | 採納 | §4、§7 #9 | 突發休市覆寫檔；freshness 以 America/New_York 判斷；卡片印出各自精確區間 |
| 🟡2 Farside 爬取脆弱性 | 部分採納 | §1.5 | UA 已由 DATA_SOURCES §6 實測 200，不改；摘要列改白名單；sum 容差動態；4xx 快速失敗 |
| 🟡3 PVP／PVE 自相矛盾、無中性區間 | 採納 | §2.3、§7 #2 | 頂部卡改為客觀命名；加 ±$0.5B 中性區間；框架與基差、直接法幣通道移說明卡 |
| 🟡4 排程、喚醒網路、drift 疲勞、Git 髒樹 | 採納 | §1.3、§5.5、§7 #4、#5 | 13:30／22:00；喚醒後就緒檢查；drift 容差；僅 final→final 通知；data 不自動 commit |
| 🟡5 單位混用 | 採納 | §4 | 單日一律 US$m；30D 與存量 US$B |
| 🟡6 預覽安全、XSS／CSP、依賴供應鏈 | 採納 | §5.2–§5.4、§6 | 綁 127.0.0.1；禁 innerHTML；CSP；完整鎖定；vendored 版本與 SHA-256；dashboard.json 契約測試 |
| 🟢1 exchange_calendars 過重 | 採納 | §4、§5.2、§6 P1 | 內建假日表＋覆寫檔，以 Farside 列交叉測試；不引入 pandas |
| 🟢2 資金費率三家交易所 | 採納（Binance＋Bybit） | §1.1 | 本機於台灣，v1 只留一組備援；Bybit 日 K 已實測 UTC 對齊，OKX 不對齊 |
| 🟢3 DeFi TVL | 採納（移至 v2） | §0、§3 | 非資金流、隨幣價漲跌、預設收合 |
| 🟢4 revision、revisions.jsonl、doctor | 採納 | §0、§1.2、§1.3 | 以 log 與 status.json 記錄 final 修正即可 |
| 🟢5 三態主題、台股配色、30D／180D 切換 | 採納（v2） | §0、§5.4、§7 #6 | 主題兩態、固定 90D，減少 ECharts 重建與狀態測試 |

## Macro Credit Stress Phase A 定案（優先於草案與審查）

1. 先驗證原有 99 項測試。只抓一次 Yahoo 9 檔 1y 日線（信用比值用 HYG/IEI），錄製檔、快取與備份限 Git 忽略目錄。另提供可在乾淨 checkout 重建的合成測資，至少 200 根定稿日線，涵蓋 260 個日曆日。
2. 加入 18:00 ET 閘門、日曆範圍檢查、末日有效列去重、同日配息加總與分割檢核。整份快照替換，只比對重疊定稿列。驗收包含盤中升級、缺漏、異常回退與冪等性。
3. 在 CLI 原有鎖內隔離更新、建置與狀態寫入。驗收限流、逾時、停用與錯誤皆不改變 5 個來源、退出碼或 dashboard.json。維持既有排程，不增加通知。
4. 用 Decimal 算 30／90／130 個日曆日指標、完整歷史重播與燈號。只輸出衍生指數、報酬、回撤、狀態與中繼資料。驗收涵蓋缺值、過期、computed_state、縮放不變性及原始價格防洩漏。
5. 獨立顯示 Macro，驗收雙軸、圖例、行動版、主題、嚴格 CSP 與單邊讀取失敗。補資料來源與操作文件，逐段跑 pytest，最後確認實際輸出、Git 忽略與 ops 測試。

### Macro Credit Stress 審查修正（M1–M3、L1、L6）

1. M1、L6：先啟動加密貨幣儀表板，再於 Macro 區塊內綁定按鈕。以 Node 驗證缺少區塊仍請求 dashboard.json，且比值圖雙軸皆涵蓋 100。
2. M2、L1：載入時檢查建置時間與預期交易日。超過 36 小時或落後超過 1 個交易日即顯示過期。停用或建置失敗時保留既有公開資料、原建置時間與最後計算結果，標示過期並加上固定錯誤訊息。驗證時間邊界、重複失敗、恢復與各視窗 start 等於 base_date。
3. M3：辨識損壞的私人快取，先在 Git 忽略的 snapshots 目錄備份完整原始位元組，再從空快取重新抓取並記錄 macro_cache_reset。驗證備份失敗時不覆寫、成功時可重建，且公開檔不含原始價格。
4. 逐段跑相關離線測試，最後執行完整 pytest 與 ops 的 test_alerts.py。

### 金融新手閱讀導引

1. 在信用市場區加入「30 秒看懂」、可收合的名詞小辭典與常駐圖說。驗收包含 9 個代號的中文名稱、功能和比值判讀，手機可點按展開。
2. 用既有訊號層級、可用數和資料狀態產生信用燈號解讀，補充 4 項指標與燈號規則。驗證平穩、留意、承壓、缺漏和過期的文案，沿用既有計算。
3. 為幣圈總覽和圖表補上常駐的白話讀法，細節以原生收合元件呈現。使用 390 px 視窗檢查兩種主題、圖表、控制項和局部捲動，最後執行完整 `pytest -q` 並檢查 CSP。

#### 白話化審查修正

1. 校正 130 個日曆日、私募信貸籃子的雜訊提醒與信用比值用語。驗收燈號的完整解讀、正常與延遲狀態、未知狀態及緩衝標籤。
2. 讓「查詢代號」展開辭典並聚焦摘要。驗收 9 檔標的的表格、圖例與提示框中文短名、訊號卡標題與圖表無障礙名稱。
3. 補齊幣圈圖表單位、系列名稱及資金費率有無資料的渲染測試。檢查 390 px 手機與 1240 px 桌機版面及嚴格 CSP，最後執行完整 `.venv/bin/pytest -q`。

## ETF 暫定淨流與晚間補跑（2026-12-15）

1. Farside 解析與離線建置共用已公布基金加總，保留定稿欄位與雙通道定稿口徑。驗收 12 月 14 日缺 ARKB，待公布日不補零，升級不報修訂。
2. 卡片、圖表與提示區分暫定日及含暫定值的 30 個日曆日累計。驗收桌機深淺色及 390 px 深色截圖。
3. 台北 21:00 沿用每日腳本，驗收時間戳變動不提交、同一事件不重送。離線執行兩套完整測試，僅提供排程範例。

### Neon 審查修正

1. Farside 與舊快照共用活躍基金判定，測試未首報、停報、舊日缺檔、結算寬限與加總檢查。離線重建驗收 2024-11-20、2026-07-27、2026-08-07 定稿，2026-12-14 暫定且缺 ARKB。
2. 驗證儀表板暫定值、雙通道定稿日及前端提示邊界。台北 21:00 補跑一併更新 ETF、穩定幣、恐懼貪婪指數、BTC 價格與資金費率等來源，任一來源有實質變化即可發布，僅時間戳變化時還原受影響的 site/data 檔案。
3. 告警狀態原子寫入，測試異常從 0 增加、送達去重、失敗重試、雙通道缺值與復原、檔案毀損及 Git 判斷。分段驗證後執行 repo 與 ops 完整離線測試。
