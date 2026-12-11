<!-- Reviewer: Antigravity (agy -p, effort high), fresh cold-read session, 2026-12-12 Asia/Taipei. 原文未改動。 -->

# 計畫審查報告（Plan Review）

> 審查對象：[PLAN.md](file:///workspace/crypto-flow-dashboard/PLAN.md)（對照 [DATA_SOURCES.md](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md) 與 [AGENTS.md](file:///workspace/crypto-flow-dashboard/AGENTS.md)）

## 總評

**結論：暫不可直接進入實作（需先修訂 [PLAN.md](file:///workspace/crypto-flow-dashboard/PLAN.md) 中 🔴 必改項目，估計修訂計畫僅需半小時，修完即可安全動工）。**

這份計畫的整體架構方向正確（Python 集中計算與測試＋純靜態前端＋本地 vendored ECharts、唯讀免金鑰、不編造資料、對來源實測有據），對穩定幣拆三層與 PVP／PVE 的誠實度也遠優於一般草案。但冷讀檢視下，計畫存在**數個會直接產出錯誤金融數字或導致排程崩潰／靜默失敗的客觀缺陷**：包含 Farside 盤後「部分公布」被誤判為 `final`、穩定幣「7 日覆寫視窗」在回溯修正時於邊界製造假資金流尖峰、異常偵測 2% 門檻完全漏接所有非 USDT／USDC 穩定幣、資金費率毫秒漂移誤殺連續兩日、CoinGecko 備援缺欄位且時間差一天，以及 macOS 無 `flock` 與 `set -e` 造成靜默失敗。修正這批硬傷並適度精簡 v1 依賴後，品質就會相當紮實。

---

## 🔴 必須修正（客觀錯誤／會造成錯誤數字或執行失敗）

### 1. Farside 盤後「部分公布（Partial Publish）」被誤判為 `final`，會產出錯誤 KPI 與 30D 數字
- **位置**：[PLAN.md §1.1](file:///workspace/crypto-flow-dashboard/PLAN.md#L11)、[§1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L29)、[§4](file:///workspace/crypto-flow-dashboard/PLAN.md#L104)、[§5.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L173)（對照 [DATA_SOURCES.md §1](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L18-L21)）
- **問題**：計畫僅將「該日所有 ETF 皆為 `-`」判定為 `pending`。然而 Farside 是在美東晚間依各發行商公布節奏**逐欄更新**（最大宗的 IBIT 常最晚公布，約美東 22:00–00:30），而排程第一次執行在 `09:30 Asia/Taipei`（冬令 `20:30 EST`／夏令 `21:30 EDT`），正值 Farside 半更新時段。此時若 BITB、ARKB 已出數但 IBIT 仍為 `-`，Farside 的 `Total` 只會加總已公布欄位（因此 `sum_check` 也會通過），計畫規則會把這筆殘缺數字直接標成 `final`，導致 KPI 與 `R30_ETF` 嚴重失真。另一方面，`-` 在 Farside 也同時代表「該基金當日零流量」或「尚未上市（如歷史上的 MSBT）」，因此也不能改成「任一欄為 `-` 就判 pending」。
- **具體修正**：
  1. 狀態細分為 `pending`（全為 `-`）／`partial`（已有部分數字但尚未過美東結算截止時間，或主要核心基金如 IBIT／FBTC／GBTC 尚缺且未過截止時間）／`final`。
  2. 加入時間閘門：美東交易日 `D` 在美東 `D+1 01:00 ET`（約 `13:00–14:00 Asia/Taipei`）之前，只要關鍵基金（例如 IBIT、FBTC、GBTC）仍有 `-`，一律標 `partial` 而非 `final`；KPI 主數字僅採最新 `final` 日。
  3. 同步將每日第一次排程由 `09:30` 延後至 `13:30–14:00 Asia/Taipei`（見 🟡 #4）。

### 2. 穩定幣「7 日覆寫視窗」遇到 DeFiLlama 回溯修正時，會在邊界憑空製造假資金流尖峰
- **位置**：[PLAN.md §1.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L46-L49)、[§4](file:///workspace/crypto-flow-dashboard/PLAN.md#L109-L111)
- **問題**：`data/stablecoins.json` 存的是**存量（level：`circulating`）**，`compute.py` 再取一階差分 `ΔX_t = C(t) − C(t−1)` 與 `R30 = C(t) − C(t−30)`。若 DeFiLlama 在第 8 天前（視窗外）回溯納入一筆 $2B 穩定幣或調整計算口徑，整條新序列其實很平滑；但依 §1.3 規則，腳本會保留 `≤ t−7` 的**舊口徑（280B）**，卻把 `t−6..t` 覆寫成**新口徑（282B）**。結果 `C(t−6)_new − C(t−7)_old` 會在 `t−6` 製造一筆完全不存在的 **+$2B 單日假流入**，並連帶污染接下來 24–30 天的 `R30_Total` 與 `R30_Others`！
- **具體修正**：
  - 區分「流量型序列（ETF）」與「存量型序列（穩定幣、TVL）」。
  - 寫入存量型序列前，檢查視窗交界日 `t−7` 是否發生口徑跳變（例如 `|new(t−7) − old(t−7)| > max($1M, 0.01%)`）。若發生，**嚴禁做半套局部覆寫**，改採以下二選一（交由 Alex 決策）：
    - (A) 中止該來源局部寫入並發出通知，待人工執行明確指令 `flowdash reconcile stablecoins` 備份舊檔後整段一致替換；
    - (B) 腳本自動將舊檔備份至 `data/snapshots/` 後，整段一致覆寫並記錄 diff 摘要，確保差分序列永不跨口徑相減。

### 3. 穩定幣單日 `|Δtotal| > 2%` 異常門檻（≈ $5.61B）過寬，完全漏接 Others 重分類衝擊
- **位置**：[PLAN.md §1.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L60)（對照 [DATA_SOURCES.md §2](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L31-L35)）
- **問題**：目前穩定幣總流通量為 `$280.56B`，2% 高達 **`$5.61B`／日**。但依實測前幾大非 USDT／USDC 穩定幣規模：`USDe $4.6B`、`USDS $4.1B`、`DAI $3.6B`、`RLUSD $3.0B`、`PYUSD $2.5B`——**全市場沒有任何一顆 Others 穩定幣超過總量 2%**。即使 DeFiLlama 單日突然納入或剔除一整顆 USDe 或 USDS，永遠不會觸發 2% 警告，卻會讓總量僅 `$38.77B`、30D 淨流僅 `-$3.54B` 的 `Others` 嚴重失真。此外，穩定幣需打 3 支獨立 API（`all`、`?stablecoin=1`、`?stablecoin=2`），計畫未規定三者必須原子化成功／失敗，若其中一支抓到不同時間快照或失敗，會直接污染 `Others = Total − USDT − USDC`。
- **具體修正**：
  1. 改為分層異常偵測：`|ΔTotal| > max($2B, 1% of Total)` **或** `|ΔOthers| > max($500M, 3% of Others)` **或** `|ΔUSDT| / |ΔUSDC| > 2%` 即標記 `anomaly`。
  2. 新增不變量檢查：`C_USDT(t) + C_USDC(t) <= C_Total(t)`（即 `Others >= 0`），否則拒絕寫入並報錯。
  3. 3 支 DeFiLlama 穩定幣端點視為單一原子任務：任一失敗則整個 `stablecoins` 更新中止，絕不局部混用。

### 4. 資金費率時間戳毫秒漂移會誤殺連續兩日，且備援 OKX／Bybit 單次請求不足 90D
- **位置**：[PLAN.md §1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L33)、[§1.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L55)、[§1.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L62-L63)、[§4](file:///workspace/crypto-flow-dashboard/PLAN.md#L114)（對照 [DATA_SOURCES.md §4](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L64)）
- **問題**：
  1. Binance `/fapi/v1/fundingRate` 的 `fundingTime` 實務上常有毫秒偏移（例如 `00:00:00.004` 或 **`23:59:59.999`**）。若未先對齊整點直接分桶，一筆 `23:59:59.999` 會讓前一日變 4 筆、當日變 2 筆，兩天同時因 `筆數 ≠ 24/h` 被判成 `null`；且原始時間戳相減推算 `h` 也不會是精確整數。
  2. 備援端點 OKX `limit=100` 僅約 **33 天**、Bybit `limit=200` 僅約 **67 天**，與 §1.5「每來源每次執行只請求一次」衝突，一旦 Binance 回 451 就無法完成 90D／120D 回補。
  3. 若 `data/funding.json` 僅以 `funding_time_utc` 為主鍵，當 Binance 短暫失敗切到 OKX，72 小時視窗覆寫可能把同 UTC 日的 3 筆混成不同 `source`（害當日變 `null`）或來回覆寫洗版 `revisions.jsonl`。
- **具體修正**：
  1. 解析時將 `funding_time_utc` 對齊至最近整點（容忍誤差 ±60 秒，超出則報異常）；`h` 四捨五入至整數小時。
  2. 日費率改定義為「同源且當日結算間隔加總等於 24h 時，`r_daily_sum = Σ rate`，年化 `APR = r_daily_sum × 365`」（8h 3 筆時數學等價，但能安全防範交易所臨時調整結算週期）。
  3. `backfill` 階段允許對 OKX／Bybit 做有上限的分頁請求（例如最多 4 頁，加 0.5s 間隔）；切換備援時以「完整 UTC 日」為單位替換，避免同日混源。

### 5. CoinGecko 作為 BTC 價格備援有 3 個結構衝突（缺 `open`、偏移 24 小時、歷史不足 120D）
- **位置**：[PLAN.md §1.1](file:///workspace/crypto-flow-dashboard/PLAN.md#L14)、[§1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L32)、[§1.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L55)（對照 [DATA_SOURCES.md §4](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L63)）
- **問題**：
  1. `data/btc_price.json` schema 要求 `open` 與 `close`，但 CoinGecko `market_chart` 只回傳 `[timestamp, price]`，沒有 `open`。
  2. CoinGecko 每日資料點在 `00:00:00 UTC`（等於當日**開盤價**），而 Binance 日 K 的 `close` 是 `23:59:59 UTC`（當日**收盤價**），直接按相同 `date` 合併會造成 **24 小時（一整天）的價格位移**。
  3. [DATA_SOURCES.md](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L63) 僅實測 `days=90`（91 點），尚未驗證是否滿足 120D 回補。
- **具體修正**：
  - 優先改用 **Bybit 或 OKX 的日 K 公開端點**當備援（與資金費率共用交易所模組、嚴格對齊 UTC 日 OHLCV、無 CoinGecko 429 風險；實作前先 `curl` 補驗寫入 `DATA_SOURCES.md`）。若堅持保留 CoinGecko，須將 `open` 改為 `number | null`、把 CoinGecko 的 `d+1 00:00 UTC` 對應到 `d` 日收盤價，並實測 `days=125`。

### 6. `daily_update.sh` 的 `flock` 與 `set -euo pipefail` 在 macOS 上會直接崩潰或靜默失敗
- **位置**：[PLAN.md §1.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L61)、[§5.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L172-L174)
- **問題**：
  1. **macOS 內建沒有 `flock` 指令**（`flock` 屬 Linux `util-linux`），`launchd` 的精簡 `PATH` 更讀不到 Homebrew 路徑，腳本會在 macOS 上立刻因 `flock: command not found` 崩潰。
  2. 腳本開啟 `set -euo pipefail`，而 §1.5 規定「部分來源失敗時 `update` 回傳 exit code ≠ 0」。在 `set -e` 下，`update` 一回傳非 0，shell 會**立即中止**——後面的 `build` 不會執行（其他成功來源的新資料不會進 UI、`status.json` 的失敗紅條也不會更新），**連最後的通知步驟都不會執行**，直接違反計畫自訂的「不允許靜默失敗」！
- **具體修正**：
  1. 防重入鎖改用 Python 標準庫 `fcntl.flock`（實作在 `flowdash` CLI 內），macOS／Linux 原生跨平台且免外部指令。
  2. `daily_update.sh` 以絕對路徑呼叫 `.venv/bin/python`，並顯式捕獲退出碼：
     ```bash
     update_rc=0; "$PYTHON" -m flowdash update || update_rc=$?
     build_rc=0;  "$PYTHON" -m flowdash build  || build_rc=$?
     ```
     無論 `update` 是否部分失敗都先跑 `build` 更新 `status.json` 與 UI 警示，再依 `update_rc`／`build_rc` 發送通知並回傳非 0。

### 7. 浮點數容差 `1e-6 USD` 違反 IEEE 754 精度下限，且 Python `json.dump` 預設允許非法 `NaN`
- **位置**：[PLAN.md §4](file:///workspace/crypto-flow-dashboard/PLAN.md#L110)、[§5.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L140-L144)
- **問題**：
  1. 穩定幣總流通量在 `$2.8 × 10^11` 數量級，IEEE 754 `float64` 在此區間的最小表示精度（1 ULP）為 `2^(38−52) ≈ 6.1 × 10^-5 USD`，比計畫寫的測試容差 `1e-6 USD` 大上 **60 倍**，實測真實數據時恆等式測試會無故失敗。
  2. Python 的 `json.dump()`／`json.dumps()` 預設 `allow_nan=True`，一旦任何 `NaN` 或 `Infinity` 漏進 `dashboard.json`，瀏覽器 `JSON.parse()` 會直接拋例外導致整個儀表板白畫面。
- **具體修正**：
  - 金額計算改用 `Decimal`，或將 `float64` 恆等式容差改為 `1e-2 USD`（`$0.01`）。
  - `store.py` 與 `build.py` 所有 JSON 寫出強制加上 `allow_nan=False`。

### 8. 90D 回補天數 `120` 差一天（off-by-one），且 `provisional → final` 判定規則缺失
- **位置**：[PLAN.md §1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L30)、[§1.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L53-L55)、[§4](file:///workspace/crypto-flow-dashboard/PLAN.md#L112)
- **問題**：
  1. Alternative.me `limit=120` 與 Binance `limit=120` 回傳的 120 筆**包含當日未收盤／provisional 點**，實際 `final` 只有 119 筆。要讓 90D 圖表最早那一天（第 90 個 final 日）算出 `R30 = C(t) − C(t−30)`，需要 **120 個 final 日（含 provisional 共 121 筆）**，因此 `--days 120` 會讓圖表第一天 `R30 = null`。
  2. 計畫未定義「何時由 `provisional` 升級為 `final`」。若在 `compute.py` 只看 `date < today_utc` 就當 `final`，萬一斷網 2 天，舊的盤中快照會被默默升格成 `final`！反之，Alternative.me FNG 是在 UTC 00:00 發布當日值（`time_until_update` 是倒數到**明天**），若一律把當日 FNG 標 `provisional` 且 KPI 只顯示 `final`，會無端讓恐懼貪婪指數永遠落後 1 天。
- **具體修正**：
  1. 回補預設改為 `--days 130`（留足 provisional、週末與連假緩衝）。
  2. 嚴格定義 `final`：`fetched_utc >= date + 1 day + settlement_buffer`（Binance 日 K 改比對 `fetched_utc > close_time_utc`）；未達標者即使過期也維持 `provisional`，不自動升格。
  3. FNG 改為 UTC 當日一旦取得即視為 `final`（仍保留 2 日覆寫視窗以接住極少見修正）。

### 9. 「列數少 >20% 作廢」規則定義矛盾且會誤殺／漏放；`last_success_utc` 破壞 `data/*.json` 冪等性
- **位置**：[PLAN.md §1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L24)、[§1.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L41)、[§1.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L50)
- **問題**：
  1. §1.3「若回應列數比既有視窗少 >20% 作廢」的「既有視窗」未定義：若指既有全檔列數（120+），日常 `update` 只抓 `limit=7` 會永遠作廢；若指 3 日覆寫視窗，缺 1 天就是 33% 立即作廢；若指全歷史（Farside 749 列），就算最近 100 天全消失（13% < 20%）反而會通過！且首次 `backfill` 既有列數為 0 會除零。
  2. §1.2 將每次執行都會變動的 `last_success_utc` 寫在 `data/*.json` 外層，與 §1.3「同回應重跑 byte-identical」直接矛盾；若 `data/*.json` 有 commit 進 Git，每天兩次空跑也會產生 6 個檔案的無意義 diff。
- **具體修正**：
  1. 改為明確覆蓋檢查：全歷史端點（Farside、DeFiLlama）要求 `新列數 >= 既有列數`（允許最多減 0 列）且重疊覆寫視窗內既有 `final` 日期 100% 存在；限量端點要求回傳筆數等於請求 `limit`（或覆寫視窗 100% 覆蓋）。
  2. 將 `last_success_utc` 等執行期中繼資料移出 `data/*.json`，集中寫入已被 `.gitignore` 的 `site/data/status.json`，讓 `data/*.json` 真正做到同輸入 100% byte-identical。

---

## 🟡 建議修正

### 1. ETF 30D 交易日曆的突發休市風險、Freshness 時區基準缺失與雙通道日期落差
- **位置**：[PLAN.md §4](file:///workspace/crypto-flow-dashboard/PLAN.md#L105-L108)、[§4](file:///workspace/crypto-flow-dashboard/PLAN.md#L118)
- **問題**：
  1. 鎖定版本的 `exchange_calendars` 無法預知未來突發休市（例如美國前總統國喪日，2025-01-09 Jimmy Carter 國喪即為先例），且套件內建日曆有年份上限；一旦遇突發休市，該日會被判缺漏，導致 `R30_ETF` **連續 30 天變 `null`**。
  2. §4 Freshness 表格的「前 1 個交易日」未明講錨定 UTC 還是 `America/New_York`。每逢週二 09:30 Asia/Taipei（週二 01:30 UTC ＝ **週一 20:30 EST**），若誤用 UTC 週二當「今天」，前 1 交易日是週一（根本還沒公布完），最新 final 是週五 → 每個平日早上都會誤亮黃燈。
  3. 週末與美國連假期間，ETF 最新 final 日會落後穩定幣 2–4 個日曆日，兩者 30D 並排比較時窗口實際上錯位 2–4 天。
- **具體修正**：
  - 明確規定 ETF Freshness 一律以 `America/New_York` 時鐘為準，並加上公布寬限（例如美東 `01:00 ET` 前以 `T−1` 交易日為應到基準）。
  - 交易日曆保留人工覆寫檔（`nyse_extra_closures.json`）應對突發休市（或直接以輕量假日表取代 `exchange_calendars`，見 🟢 #1）。
  - KPI 卡與雙通道比較卡必須明確印出各自的精確計算區間（例如 `ETF 30D (11/12–12/10, n=20)` vs `穩定幣 30D (11/11–12/11 UTC)`）。

### 2. Farside 爬取脆弱性：User-Agent 未實測、頁尾摘要列不只 `Total`、sum check 容差 `0.2` 易誤報
- **位置**：[PLAN.md §1.1](file:///workspace/crypto-flow-dashboard/PLAN.md#L11)、[§1.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L59)、[§1.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L63)（對照 [DATA_SOURCES.md](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L4)）
- **問題**：
  1. `DATA_SOURCES.md` 實測 Farside 用的是 `Mozilla/5.0`，但 `PLAN.md` 改成自訂機器人風格 UA `crypto-flow-dashboard/0.1`，未經驗證，有被 Cloudflare／WAF 擋 403 的風險。
  2. Farside 表格底部常見 `Total`、`Average`、`Maximum`、`Minimum` 多列摘要，而非只有最後一列 `Total`。
  3. 目前有 12 檔 ETF，每檔四捨五入至小數第 1 位（單檔最大誤差 ±0.05），12 檔加總誤差上限為 `0.6`（常態容易落在 `0.2–0.3`），設 `≤ 0.2` 會頻繁觸發 `sum_check_failed` 假警報。
  4. §1.5 對所有失敗重試 3 次退避（共 14 秒），但對 `451`／`403`／`404` 這類永久性錯誤重試毫無意義。
- **具體修正**：
  - P1 實作前先用計畫 UA 實測 Farside；若 403 則改回一般瀏覽器 UA。
  - 日期列改用嚴格 regex（`^\d{1,2}\s+[A-Za-z]{3}\s+\d{4}$`）白名單篩選，並檢查被略過的尾列名稱是否皆屬已知摘要集合（若出現未知列則報錯提醒改版）。
  - `sum_check` 容差改為動態門檻：`max(0.2, 0.05 * n_non_null_funds + 0.05)`。
  - HTTP 重試僅針對 5xx、網路逾時、`408`、`429`；其餘 4xx（含 Binance `451`）立即 fast-fail 並切換備援。日常 `update` 可考慮把 `farside.co.uk/btc/` 列為輕量備用 URL。

### 3. PVP／PVE 論述自我矛盾、缺少中性區間，且漏掉重要場外通道與基差套利雜訊
- **位置**：[PLAN.md §2.1](file:///workspace/crypto-flow-dashboard/PLAN.md#L73-L77)、[§2.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L92)
- **問題**：
  1. §2.1 明確警告「避免直接在 UI 寫『現在是 PVP』」，但 §2.3 仍在頁面最上方放一張顯眼的「資金環境」2×2 卡片寫「偏 PVE 環境／偏 PVP 環境」。對看盤做真金白銀決策的人而言，這種頂部標籤具強烈錨定效應。
  2. 2×2 象限以 `> 0` / `< 0` 一刀切，當兩指標接近零軸（如 `+$0.02B` vs `-$0.01B`）會頻繁翻轉誤導。
  3. 論述漏了兩個對現代 BTC 市場極關鍵的反例：**BTC ETF 大量流入其實來自對沖基金「現貨 ETF 多＋CME 期貨空」的 Delta 中性基差套利（非方向性 PVE 買盤）**；反過來，**交易所直接法幣電匯（Coinbase／Upbit 等）與上市公司儲備買幣（如 Strategy／MSTR）**屬於真實場外法幣進場，卻完全不會反映在 BTC ETF 或 USDT／USDC 增發上。
- **具體修正**：
  - 卡片改為純客觀命名，如 **「雙通道資金流向（ETF × 法幣型穩定幣 30D）」**，四象限文字改為「雙通道淨流入／雙通道淨流出／通道分歧／中性（近零）」，並加入**中性區間（deadband，例如 `±$0.5B`）**。
  - 將 PVP／PVE 判讀框架、基差套利雜訊與直接法幣通道等限制移入可展開的 `?` 說明卡中。

### 4. 排程時機、Mac 睡眠喚醒網路延遲、`historical_drift` 警報疲勞與 Git 髒工作區
- **位置**：[PLAN.md §1.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L42-L49)、[§5.5](file:///workspace/crypto-flow-dashboard/PLAN.md#L172-L175)、[§7 #6](file:///workspace/crypto-flow-dashboard/PLAN.md#L207)
- **問題**：
  1. `09:30 Asia/Taipei` 正逢 Farside 盤後半公布與 UTC 換日後不久，抓到 `partial`／`provisional` 的機率極高。
  2. Mac 睡眠喚醒時 `launchd` 會立刻觸發，常早於 Wi-Fi／DNS 重連完成（3–15 秒）；且 `osascript` 通知在 DarkWake 會失效、平時 5 秒自動消失易漏看。
  3. `historical_drift` 未設容差，DeFiLlama 只要有 `$0.01` 的浮點重算就會天天跳通知；且把每日正常的 `provisional → final` 寫進 `revisions.jsonl` 會淹沒真正值得警覺的 `final → final` 歷史竄改。
  4. 若 `data/*.json` 追蹤在 Git，而 `launchd` 每天自動修改檔案，Alex 的開發目錄會長期處於 dirty state，改前端時容易誤覆蓋或混進 commit。
- **具體修正**：
  - 排程改為 `13:30` 與 `22:00 Asia/Taipei`（約美東 `00:30`／`09:00 EST`）；喚醒後先做最長 30 秒的網路連線就緒檢查再抓取。
  - `historical_drift` 加上實質容差（例如穩定幣／TVL `max($1M, 0.01%)`、ETF `0.05 US$m`）；僅在 **`final` 列數值被修改**時才記錄 revision 並通知。
  - 明確規劃 `data/` 的 Git 寫入策略（見下方「需 Alex 決策的項目」），並加上 `logs/` 超過 30 天自動清理。

### 5. 單位混用與穩定幣單日小額精度不足
- **位置**：[PLAN.md §4](file:///workspace/crypto-flow-dashboard/PLAN.md#L113)、[§5.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L167)（對照 [DATA_SOURCES.md §2](file:///workspace/crypto-flow-dashboard/DATA_SOURCES.md#L42)）
- **問題**：穩定幣單日淨流常為數千萬美元（如實測 `USDC +$0.033B`、`USDT -$0.025B`），固定以 `US$B` 取 2 位小數會變成 `+$0.03B`、`-$0.03B`，低於 `$5M` 更會顯示為 `$0.00B` 看似零流量；同時 ETF 單日用 `US$m`、穩定幣單日用 `US$B`，跨圖表直覺不易對照。
- **具體修正**：統一慣例為「**所有單日流量與圖表長條以 `US$m`（或 `< $1B` 自動顯示 `US$m`）呈現，所有 30D 滾動指標與流通量以 `US$B`（2 位小數）呈現**」，並在雙軸圖表明確標註左右軸單位。

### 6. 本機預覽安全、前端 XSS／CSP 與依賴供應鏈補強
- **位置**：[PLAN.md §5.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L158-L163)、[§5.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L168)、[§6](file:///workspace/crypto-flow-dashboard/PLAN.md#L185-L193)
- **問題**：
  1. `python -m http.server 8000 -d site` 預設綁定 `0.0.0.0`，會對區網（咖啡廳／辦公室 Wi-Fi）開放。
  2. 純靜態 JS 若用 `innerHTML` 插入外部來源字串（如 Farside 新基金表頭、錯誤訊息），存在 DOM XSS 風險。
  3. `requirements.txt` 僅鎖頂層套件無法鎖定遞移依賴（`urllib3` 等）；vendored `echarts.min.js` 未記錄版本與 SHA-256 雜湊；P5 前端完全靠人工目視，缺少 `dashboard.json` 的 schema／契約測試。
- **具體修正**：
  - 預覽指令強制加上 `--bind 127.0.0.1`。
  - 前端嚴禁對外部資料使用 `innerHTML`（全面改用 `textContent`），將 `<head>` 內聯主題腳本改為外部同步載入 `<script src="theme-init.js"></script>`（一樣無閃爍），並加上嚴格 CSP `<meta>`。
  - 使用 `pip-compile`（或完整 `requirements.lock`）鎖定所有遞移依賴；BeautifulSoup 指定內建 `html.parser`（免裝 `lxml`）；在 README 記錄 vendored ECharts 版本、來源與 SHA-256；補一個 pytest 驗證 `site/data/dashboard.json` 契約（欄位完整、無 `NaN`）。

---

## 🟢 可延後／過度工程（個人專案 v1 建議精簡）

### 1. `exchange_calendars` 依賴過重（連帶引入 `pandas`＋`numpy` 約 200 MB）
- **位置**：[PLAN.md §4](file:///workspace/crypto-flow-dashboard/PLAN.md#L108)、[§5.3](file:///workspace/crypto-flow-dashboard/PLAN.md#L158)
- **建議**：這個專案其餘地方完全不需要 `pandas` 或 `numpy`。NYSE 每年固定假日僅 ~10 天，改用一份內建的輕量 `nyse_holidays.json`（涵蓋 2024–2030，並以 Farside 既有的 749 筆真實歷史列做交叉測試驗證）＋突發休市覆寫清單，零重型依賴、啟動快、供應鏈面小，也更容易應對國喪等突發休市。

### 2. 資金費率在 v1 同時串接 3 家交易所（Binance → OKX → Bybit）
- **位置**：[PLAN.md §1.1](file:///workspace/crypto-flow-dashboard/PLAN.md#L15)、[§5.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L139)
- **建議**：本機跑在台灣的 Mac（Binance 實測 200），對一個選配健康度指標維護 3 套解析器、分頁與 fixture 屬於過度工程。v1 留 **1 主 1 備**即可（例如 Binance 主＋Bybit 或 OKX 擇一備援，同時複用同一家備援抓 BTC 日 K 取代 CoinGecko）；第 3 家留到 v2。

### 3. DeFi 總 TVL（預設已收合且非資金流指標）
- **位置**：[PLAN.md §3](file:///workspace/crypto-flow-dashboard/PLAN.md#L100)、[§7 #8](file:///workspace/crypto-flow-dashboard/PLAN.md#L209)
- **建議**：計畫自己已指出 TVL 隨幣價機械性漲跌、不是資金流，預設又收合。v1 先砍掉可少維護 1 支抓取器、1 個資料檔、1 顆 freshness badge 與 1 張圖表，讓 v1 更聚焦在核心資金流；有需要再於 v2 加回。

### 4. 每列 `revision` 計數器、`data/revisions.jsonl` 與 `cli doctor` 子命令
- **位置**：[PLAN.md §1.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L29-L35)、[§5.2](file:///workspace/crypto-flow-dashboard/PLAN.md#L145)
- **建議**：個人專案在已有 `logs/YYYY-MM-DD.log` 與 `status.json` 的前提下，每列再塞 `revision` 計數器會增加 schema 與測試維護成本。v1 只需在 log 與 `status.json` 記錄「意外的 `final` 歷史變動」，`revisions.jsonl` 與 `doctor` 子命令皆可延後。

### 5. 前端三態主題（`system`/`light`/`dark`）、台股紅漲綠跌切換與 30D／180D 範圍切換
- **位置**：[PLAN.md §5.4](file:///workspace/crypto-flow-dashboard/PLAN.md#L168)、[§7 #2–3](file:///workspace/crypto-flow-dashboard/PLAN.md#L203-L204)
- **建議**：v1 做 `light`／`dark` 兩態切換（首次載入自動讀取 `prefers-color-scheme`）＋固定 `90D` 檢視即可（底層仍可保留全部歷史）；台股紅漲綠跌切換與 30D／180D 切換放到 v2，大幅減少 ECharts 重建與 CSS 狀態測試負擔。

---

## 需 Alex 決策的項目

1. **DeFiLlama 視窗外（>7 天）歷史回溯修正的處理原則**（對應 🔴 #2）：
   - **選項 A（保守／人工確認）**：偵測到視窗外口徑變動時暫停穩定幣更新並發通知，由你手動執行 `flowdash reconcile stablecoins` 備份後整段一致重刷。
   - **選項 B（自動一致更新）**：腳本自動備份舊快照後，整段一致覆寫並輸出 diff 報告通知（無假資金流尖峰、免手動介入，仍遵守「只由腳本寫入」）。
2. **「資金環境」象限卡的命名與定位**（對應 🟡 #3）：
   - 是否同意將卡片改為客觀描述（「雙通道資金流向：ETF × 法幣型穩定幣 30D」＋中性區間 `±$0.5B`），把 PVP／PVE 框架與基差套利／直接法幣通道等限制移到說明 tooltip？
3. **ETF 盤後「部分公布（如 IBIT 尚未出數）」的呈現偏好**（對應 🔴 #1）：
   - 該日一律視為 `partial`（KPI 維持前一個完整交易日、圖表留白或淡色標「更新中」），是否符合你的看盤習慣？
4. **`data/*.json` 自動更新與 Git 工作區如何並存**（對應 🟡 #4）：
   - `launchd` 每日更新 `data/*.json` 後，你希望：(a) 腳本不自動 commit，接受本機 repo 常駐未提交變更；(b) `data/` 移出程式 repo（放本機資料夾＋定期備份，不跟開發工作區打架）；還是 (c) 建獨立資料更新用 clone 並自動 commit？
5. **排程時間與失敗通知管道**（對應 🟡 #4）：
   - 是否同意將第一次更新由 `09:30` 改為 `13:30 Asia/Taipei`（避開 Farside 盤後半公布尖峰）、第二次維持 `22:00`？
   - macOS 桌面通知 5 秒就會消失，若筆電常合上或不在電腦前，是否 v1 就維持「桌面通知＋開啟頁面的紅色橫幅」，還是未來 v2 考慮接 Telegram 推播？
6. **v1 精簡範圍確認**（對應 🟢 #1–5）：
   - 是否同意 v1 砍掉預設收合的 DeFi TVL、資金費率只留 1 家備援（並共用其日 K 取代 CoinGecko）、改用輕量 NYSE 假日表取代 `exchange_calendars`、以及延後台股紅漲綠跌／180D 切換至 v2？
