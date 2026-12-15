# DATA_SOURCES.md — 已驗證資料來源

> 驗證時間：2026-12-12 00:10–00:25（Asia/Taipei，UTC+8）＝ 2026-12-11 16:10–16:25 UTC。
> 驗證方式：從本機 box 直接以 `curl -L -A 'Mozilla/5.0'` 實際請求（全部免金鑰），以下數字皆來自實際回應，非推估。
> 時區慣例：所有來源的「日」皆以 **UTC 日** 為準（DeFiLlama、Alternative.me、Binance 日 K 為 UTC 00:00；Farside 為美股交易日，即 US/Eastern 交易日，但用 `DD Mon YYYY` 標示）。Dashboard 顯示時需標明「UTC 日」。

## 1. BTC 現貨 ETF 每日淨流入／出

| 來源 | URL | HTTP | 結果 |
|---|---|---|---|
| **Farside（主）** | `https://farside.co.uk/bitcoin-etf-flow-all-data/` | 200（無 Cloudflare 挑戰，883 KB HTML） | 749 個日期列，2024-01-11 → 2026-12-11；最近 90 個日曆日內有 **64 個交易日**列 |
| Farside（近期版） | `https://farside.co.uk/btc/` | 200（294 KB） | 僅近期資料，建議用 all-data 頁 |
| Bitbo（備援候選） | `https://bitbo.io/treasuries/etf-flows/` | 200 | 頁面可取得，但最新只到 2026-12-08（較 Farside 落後 2 個交易日），僅近期少數列，需另行驗證歷史深度 → 只當人工交叉核對，不當自動備援 |
| SoSoValue | `https://sosovalue.com/assets/etf/us-btc-spot`、`https://api.sosovalue.xyz/openapi/v2/etf/historicalInflowChart` | **403**（Cloudflare 擋） | ❌ 不可用 |
| Coinglass | `https://open-api.coinglass.com/public/v2/indicator/bitcoin_etf_flows` | **500** | ❌ 不可用（舊 API 已失效）；`https://www.coinglass.com/bitcoin-etf` 為 200 的前端頁（Next.js），無穩定公開 JSON，未採用 |

台北 13:30 更新，建議 21:00 補跑。部分公布或尚未定稿時，`provisional_total_usd_m` 加總已公布的基金（含零），`missing_funds` 列出缺值代號，`total_usd_m` 保持 null。當日或前一個有公布數值的交易日曾報值（含零）的基金視為活躍，未首報或連續停報的空欄不列為缺檔。缺檔寬限至下一個交易日開始報值或到達其定稿門檻，以較早者為準。超過寬限且已過本日定稿門檻，缺檔日有來源 Total 並通過加總檢查即可定稿，分項仍保留 null。整日未公布不補零。30 個日曆日內若有暫定日，累計標記 `rolling_30d_includes_provisional`，若有交易日完全缺值則留白。雙通道只採定稿資料。

**Farside 解析細節與怪癖（實測）**
- 表格 `<table class="etf">`，欄位：Date、IBIT、FBTC、BITB、ARKB、BTCO、EZBC、BRRR、HODL、BTCW、MSBT、GBTC、BTC、Total。**單位：US$ 百萬（US$m）**。
- 負數以括號表示：`(715.6)` ＝ −715.6；無資料以 `-` 表示；千分位逗號（如 `60,066`）。
- **最後一列 `Total`（累計）要排除**，不是日期列。
- **最新日期列（2026-12-11）所有 ETF 皆為 `-`、Total 顯示 `0.0`＝尚未公布，不是真的 0**。必須把「該日全為 `-`」判定為 pending（null），不得當成 0 流量。
- **美國假日／週末不會出現列**（實測 2026-11-26 感恩節、2025-12-25、2026-01-01 皆無列）。因此資料為「交易日序列」，不是連續日曆日。
- 最近有效資料：2026-12-10 Total = −40.8；2026-12-09 = +177.1；2026-12-08 = +418.2；2026-12-07 = +214.0；2026-12-04 = −535.7。
- 欄位集合會隨新 ETF 上市增加（如近期出現 MSBT），解析時要以表頭名稱對應，不可寫死欄位位置；定稿只信 `Total` 欄並與各欄加總做 sanity check。
- 非官方 API，屬 HTML 爬取；請低頻（每日 1–2 次）、帶合理 User-Agent。

## 2. 穩定幣每日淨流入／出（DeFiLlama Stablecoins，免金鑰）

| URL | HTTP | 大小 | 結果 |
|---|---|---|---|
| `https://stablecoins.llama.fi/stablecoincharts/all` | 200 | 1.4 MB | 3300 筆日資料，2017-11-29 → **2026-12-11**（UTC 日），連續無缺日；`totalCirculatingUSD.peggedUSD` = 全部 USD 錨定穩定幣流通量 ≈ **$280.56B**（2026-12-11） |
| `https://stablecoins.llama.fi/stablecoincharts/all?stablecoin=1`（USDT） | 200 | 428 KB | 3300 筆，→ 2026-12-11，USDT ≈ **$172.19B** |
| `https://stablecoins.llama.fi/stablecoincharts/all?stablecoin=2`（USDC） | 200 | 362 KB | 3014 筆，→ 2026-12-11，USDC ≈ **$69.60B** |
| `https://stablecoins.llama.fi/stablecoin/1`、`/stablecoin/2` | 200 | 22–24 MB | 可用，但含各鏈明細、檔案很大 → **不建議每日抓**，用上面 `?stablecoin=` 版本即可 |
| `https://stablecoins.llama.fi/stablecoins?includePrices=false` | 200 | 600 KB | 477 個資產，含 id／symbol／pegType／circulating；用來取得 Top N 排行（USDT 172.2B、USDC 69.6B、USDe 4.6B、USDS 4.1B、DAI 3.6B、RLUSD 3.0B、USDG 2.5B、PYUSD 2.5B） |

**淨流入／出的定義與實測運算**
- DeFiLlama 只給「流通量（circulating supply）」時間序列，**沒有直接的 mint/burn 欄位**。日淨流量 = 流通量(t) − 流通量(t−1)（＝ 淨增發／淨銷毀，USD）。`totalMintedUSD`／`totalBridgedToUSD` 在總表為 0，不可用。
- 以 `totalCirculatingUSD.peggedUSD` 實測（連續 121 天無缺日）：
  - 近 30 天（日曆日）淨流量：**Total −$7.64B；USDT −$3.55B；USDC −$0.55B；Others −$3.54B**
  - 近 90 天：Total −$19.13B；USDT −$11.27B；USDC −$4.86B；Others −$3.00B
  - 最近 3 日（total / USDT / USDC，$B）：12-09 +0.821/+0.588/+0.033；12-10 +0.520/−0.097/+0.538；12-11 −0.171/−0.025/−0.292
- Others = Total − USDT − USDC（以相同 `totalCirculatingUSD` 欄位計，確保恆等式成立）。
- 怪癖：
  - **最新一個點（當日 UTC 00:00 標籤）為即時快照、尚未收斂**，隔日可能被修正 → 每日更新要重抓並覆寫最近 ≥3 天（冪等 upsert），並在 UI 標示最新一日為 provisional。
  - `/stablecoincharts/all` 的 total 與「list 端點各幣加總」有 ~0.6% 差距（280.56B vs 282.25B），因為後者未做價格調整；同一張圖表內務必用同一欄位計算。
  - 流通量含「錨定偏離／價格換算」，極小幅度波動可能只是重新計價；另 DeFiLlama 偶有回溯修正與新資產納入（會讓 total 產生非資金流的跳動）。
  - USDS／DAI 供給變動與 DeFi 借貸（CDP）相關，USDe 為合成穩定幣（基差交易），其變動不完全等於「場外新資金進場」，需在說明中註記。

## 3. 恐懼貪婪指數（Alternative.me）

| URL | HTTP | 結果 |
|---|---|---|
| `https://api.alternative.me/fng/?limit=90&format=json` | 200（8.6 KB） | 90 筆，2026-09-13 → **2026-12-11**（UTC 00:00），連續無缺日；最新值 **5（Extreme Fear）**；回應含 `time_until_update`（秒） |
| `https://api.alternative.me/fng/?limit=0&format=json` | 200（305 KB） | 3232 筆全歷史（2018 起） |

怪癖：`value` 為字串；`timestamp` 為 UTC 秒；最新一筆為「當日」值，會在當日更新時間（`time_until_update`）後改變 → 同樣覆寫最近 ≥2 天。

## 4. 選配健康度指標（全部實測可用、免金鑰、≥90 天）

| 指標 | URL | HTTP | 結果 |
|---|---|---|---|
| **BTC 價格（疊圖）** | `https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=120` | 200 | 120 筆日 K，2026-08-14 → 2026-12-11（UTC，最新日為未收盤日），2026-12-11 開 46,921 / 收盤中 46,751。備援：CoinGecko `https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=90&interval=daily` 200，91 點（2026-09-13 → 2026-12-11） |
| **BTC 永續資金費率** | `https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=1000` | 200 | 500 筆（每 8 小時一筆），2026-06-28 → 2026-12-11 16:00 UTC；最新 +0.0000030（≈ 0）。備援：OKX `https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=100`（200，code 0）、Bybit `https://api.bybit.com/v5/market/funding/history?category=linear&symbol=BTCUSDT&limit=200`（200，retCode 0） |
| **DeFi 總 TVL** | `https://api.llama.fi/v2/historicalChainTvl` | 200（125 KB） | 3363 筆，2017-09-27 → **2026-12-11**，最新 ≈ **$58.38B**（`tvl` 單位 USD） |
| BTC Dominance（現值） | `https://api.coingecko.com/api/v3/global` | 200 | 僅「現值」54.13%（2026-12-11 16:11 UTC）；**無免金鑰的 90 天歷史** → 不列入 90D 圖表，最多做當日數字 |

怪癖：
- Binance Futures OI 歷史 `/futures/data/openInterestHist?period=1d&limit=90` 實測只回 **30 筆** → 不滿足 90D，**不採用**。
- Binance 在部分地區（如美國 IP）會 451 擋；本 box 200。更新腳本需有 OKX／Bybit 備援。
- CoinGecko 免金鑰有速率限制（HTTP 429 風險）；只當備援／現值。
- 日資金費率 = 當日（UTC）3 筆 8h 費率的**加總**或平均，需在定義中明講（建議：平均費率與年化 ×3×365 皆於 PLAN 定義）。

## 5. 摘要

| 需求 | 採用來源 | 狀態 | 最新日期 | 列數（90D 內） |
|---|---|---|---|---|
| BTC ETF 每日淨流 | Farside all-data | ✅ | 最新有效 2026-12-10（12-11 pending） | 64 個交易日 |
| 穩定幣 Total／USDT／USDC | DeFiLlama `stablecoincharts/all`(+`?stablecoin=1,2`) | ✅ | 2026-12-11 UTC（provisional） | 90 個日曆日（連續） |
| 恐懼貪婪 | Alternative.me | ✅ | 2026-12-11 UTC | 90 |
| 健康度 | Binance 日 K、Binance 資金費率、DeFiLlama TVL | ✅ | 2026-12-11 | ≥90 |
| 被擋／替換 | SoSoValue(403)、Coinglass API(500) → 以 Farside 取代；Bitbo 僅人工交叉核對 | ❌ | — | — |

## 6. 補充驗證（計畫審查後追加，2026-12-12 約 00:50 Asia/Taipei）

| 項目 | URL | 結果 |
|---|---|---|
| Farside 使用計畫 UA | `https://farside.co.uk/bitcoin-etf-flow-all-data/`，UA `crypto-flow-dashboard/0.1 (personal, read-only)` | 200，870 KB，無 Cloudflare 挑戰 → 自訂 UA 可用 |
| Bybit 日 K（價格備援，建議） | `https://api.bybit.com/v5/market/kline?category=linear&symbol=BTCUSDT&interval=D&limit=200` | 200，retCode 0，200 筆，**UTC 00:00 對齊**，2026-05-26 → 2026-12-11 |
| OKX 日 K | `https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT&bar=1D&limit=100` | 200，100 筆，**但日 K 以 16:00 UTC（＝UTC+8 午夜）為界**，與 UTC 日不對齊；若要用須改 `bar=1Dutc`（未驗證）→ 不建議當備援 |
| CoinGecko 120D+ | `https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=125&interval=daily` | 200，126 點；每日點為 00:00 UTC 時間戳（語意為當日開盤附近價，非收盤），**與 Binance／Bybit 日 K 不可直接同日對齊** |
| Alternative.me 130 天 | `https://api.alternative.me/fng/?limit=130&format=json` | 200，130 筆 |
| Binance 資金費率時間戳 | `.../fapi/v1/fundingRate?symbol=BTCUSDT&limit=1000&startTime=...` | 200；`fundingTime` 實測帶 **0–4 ms 偏移**（如 …00.002、…00.004）→ 解析時必須對齊整點再分桶 |
| OKX 資金費率歷史 | `.../public/funding-rate-history?instId=BTC-USDT-SWAP&limit=100` | 200；單次 100 筆 ≈ 33 天（2026-11-08 起）→ 單次請求不足 90D，需分頁 |
| Bybit 資金費率歷史 | `.../v5/market/funding/history?category=linear&symbol=BTCUSDT&limit=200` | 200；單次 200 筆 ≈ 67 天（2026-10-06 起）→ 單次請求不足 90D，需分頁 |

## 7. v1 實作驗證

錄製時間為 2026-12-11 16:56:42 UTC。裁切方式及實際請求 URL 參見 [錄製 fixture 說明](tests/fixtures/recorded/README.md)。v1 的擷取與結算口徑如下。

| 來源 | 觀測日與單位 | 更新及計算 |
|---|---|---|
| Farside | 美東交易日，US$m | 每交易日盤後更新。美東次日 01:00 後，基金齊備且有來源 Total 才定稿。按 30 個日曆日內的交易日加總 |
| DeFiLlama | UTC 日，USD | 每日存量，當日可隨即時快照變動。取 USD 錨定的流通量與前日或 30 日前作差 |
| Alternative.me | UTC 日，0–100 分 | 每日一筆，取得即 final，最近 2 日可修正。30 日曆日均值須有連續觀測 |
| Binance／Bybit 價格 | UTC 日，USDT／BTC | 日更請求 4 筆現貨／永續日 K，UTC 次日 01:00 才定稿。Bybit 備援可補新日與更新暫定日，已定稿的 Binance 現貨列維持原值 |
| Binance／Bybit 資金費率 | UTC 整點，比率 | 錄製時兩者每 8 小時結算。每日更新保留 UTC 日起點落在最近 72 小時內的資料，另讀前一日以推算首筆間隔。單一來源 UTC 日的結算間隔限 1、2、4 或 8 小時，總和須為 24 小時。完整日內各筆費率加總後乘 365 得簡單年化。7 日曆日均值只取有效日 |

- **NYSE 交叉檢查**。Farside 的 749 個日期列中，733 個為交易日，覆蓋 2024-01-11 至 2026-12-11 期間所有應有交易日。另有 16 個全基金為破折號、Total 為 0.0 的休市占位，解析時排除，其中包含 2025-01-09 國喪休市。2024–2028 已與公告核對，2029–2030 為依 NYSE 規則預列，待年度公告確認。 [NYSE 2024–2026 公告](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) · [NYSE 2026–2028 日曆](https://www.nyse.com/trade/hours-calendars) · [國喪休市公告](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx) · [NYSE 休市規則](https://www.nyse.com/publicdocs/nyse/regulation/nyse/NYSE_Rules.pdf#page=44)
- **Farside 結算**。錄製檔中 2026-12-11 為 pending，12-10 為 −40.8 US$m，12-09 為 +177.1 US$m。動態容差在該份全歷史錄製中未觸發加總異常。單次錄製無法確認 IBIT 的盤後公布時間，程式與 DST 測試依 PLAN §4 的閘門執行。
- **DeFiLlama 原子讀取**。同份錄製的 3,300 日範圍內，三值齊備的日期均滿足 Others ≥ 0。USDC 比 Total 與 USDT 晚出現的歷史以 null 表示。
- **限量端點與分頁**。錄製確認 Binance 日 K 取得 130 筆、Bybit 日 K 取得 200 筆。兩家費率均已驗證欄位與時間對齊，Binance 以 startTime 向前分段，Bybit 依官方文件使用 endTime 分頁。錄製回應沒有游標，程式也支援回應提供 nextPageCursor 時續頁。跨頁行為由 mock 驗證。 [Binance 資金費率 API](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-History) · [Bybit 日 K](https://bybit-exchange.github.io/docs/v5/market/kline) · [Bybit 資金費率 API](https://bybit-exchange.github.io/docs/v5/market/history-fund-rate)
- **Alternative.me**。錄製中 UTC 當日值為 5（Extreme Fear），倒數接近下一個 UTC 換日。v1 採取得即 final，並在 2 日窗內接受修訂。

## 8. Macro Credit Stress（Yahoo Finance）

- [Yahoo Finance](https://finance.yahoo.com/) 的公開 chart 端點為 `https://query1.finance.yahoo.com/v8/finance/chart/<ticker>?range=1y&interval=1d&events=div,splits`。依序抓取 BIZD、ARCC、OWL、ARES、APO、SPY、XLF、HYG、IEI。每檔一次唯讀 GET，間隔 1.5 秒，沿用專案 UA、20 秒 timeout、408／429／5xx 與傳輸錯誤的 2／4／8 秒退避。重試後仍遇 429、憑證錯誤或連續兩檔傳輸失敗即停止，本輪超過 120 秒不再開始新請求。
- 每日 13:30、22:00 Asia/Taipei 隨原排程執行。日線時間戳轉 America/New_York 後按 NYSE 交易日認列，含半日市一律當日 18:00 ET 定稿。盤中資料只留本機，排除於計算與歷史修訂比較。抓取與建置時間以 UTC 記錄。美股交易日不平移，與幣圈 UTC 日分開呈現。債市與股市休市日可能不同，債券 ETF 仍依股票交易日曆，債市休市時應留意流動性。
- 本機單位為 USD／股。只用 Yahoo 除息與分割調整後的 `adjclose` 計算，`close` 用來驗證調整。每檔至少 200 根定稿日線，快照整份替換，不逐列合併。重疊定稿日的調整價倍率相對中位數差異超過 0.0005 時，先在 `data/macro_raw/snapshots/` 備份。拒收倒退、遺失既有範圍內定稿日或異常快照。原始回應、快取與備份不進 Git 或網站。
- 末日重複列取最後一組有效價格，空值不覆蓋有效列。多筆配息事件依美東除息日加總。令 r = adjclose / close，前一交易日與當日皆定稿且當日無分割時，檢查 r(前日) / r(當日) 是否等於 1 − 配息合計 / 前日收盤。絕對容差取 0.0001 與配息率的 1/4 之較小值。分割日檢查兩種價格的當日／前日比值，接近分割分母／分子即拒收（相對容差最多 8%，且不超過分割比與 1 距離的一半）。缺少可比定稿日或同日分割與配息時註記無法驗證的事件。相鄰交易日調整價變動超過 40% 亦拒收。

### 指標與缺值

- 終點 D 為截至應到日 BIZD、XLF、SPY、HYG、IEI 最新共同定稿日。個股另列最新定稿日。較應到日落後一個交易日顯示延遲，更舊顯示過期並保留最後計算狀態。核心抓取失敗時即使有當日快取也標為延遲。日曆超出內建範圍時指標為空。
- 30D／90D／130D 都是日曆日。基準 b 為不晚於 D − W 的最後交易日。報酬 = P(D) / P(b) − 1，回撤 = P(D) / 期間最高調整價 − 1，對 SPY 超額 = 同期報酬差。籃子為 ARCC、OWL、ARES、APO 等權 30D 報酬平均減 SPY，缺任一成員即無值。比值只用兩腿同日定稿資料。公開指數為 100 × 當日值 / 基準值（3 位小數），報酬與回撤為小數比例（6 位小數），不提供美元報價。
- 交易日缺值不補。基準日缺值時整條指數為 null，其他缺值只中斷該點。統計需起訖完整且含基準日在內至少 90% 的交易日有值。無共同日顯示資料不足。
- 燈號從 1 年快照最早共同日重播，僅輸出最近 130 個日曆日的歷史。含回撤暖機約需 260 個日曆日。低於或等於門檻立即進入，回升超過該門檻的 80% 才退出。缺值當天訊號不可用，下次沿用上一有效等級判斷緩衝。期間內無轉換時 previous_state 與 changed_on 皆為 null。少於 3 項可用即資料不足，2 項承壓即承壓，1 項承壓或至少 2 項留意即留意，其餘平穩。

### 錄製與門檻合理性檢查

2026-12-13 10:26 UTC 使用專案 UA 取得 9 份 HTTP 200，每檔 251 根日線，截至 2026-12-11，末筆時間 09:30 ET。均含調整價與配息事件，未觀測到分割或盤中末筆。調整因子最大絕對殘差小於 0.000001。以下按該次快照內可用滾動觀測值取含端點的線性分位數，僅供檢查量級。

| 訊號 | 留意／承壓 | 觀測數 | P3 | P10 | P50 |
|---|---|---:|---:|---:|---:|
| BIZD/XLF 30D | −5%／−10% | 232 | −6.643% | −5.526% | −0.822% |
| HYG/IEI 30D | −1.5%／−3% | 232 | −1.656% | −1.190% | +0.269% |
| 籃子對 SPY 30D | −8%／−15% | 232 | −16.885% | −14.015% | −2.275% |
| BIZD 130D 回撤 | −8%／−15% | 164 | −10.574% | −9.716% | −5.487% |

HYG/IEI 受存續期差異與流動性影響，不能直接換算信用利差。BIZD 與 ARCC、ARES、OWL 有成分或產業重疊，訊號亦有相關性。滾動視窗高度重疊，單年樣本不足以校準門檻，沿用 Phase A 初值。
