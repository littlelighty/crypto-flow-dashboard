# 真實錄製測試資料

錄製時間為 2026-12-11T16:56:42Z。以下為原始回應的裁切，保留所測欄位與值。完整錄製檔在本機 raw/，測試只讀取本目錄內的裁切版。

| 檔案 | 請求 URL | 裁切內容 |
|---|---|---|
| farside_all.html | https://farside.co.uk/bitcoin-etf-flow-all-data/ | 表頭、最早與最近日期列、摘要列，移除樣式與標記屬性 |
| farside_dates.csv | https://farside.co.uk/bitcoin-etf-flow-all-data/ | 749 個日期列的日期標籤、基金全為破折號的判定與 Total，供 NYSE 日曆交叉測試 |
| defillama_all.json | https://stablecoins.llama.fi/stablecoincharts/all | 最近 35 日的日期與 totalCirculatingUSD.peggedUSD |
| defillama_usdt.json | https://stablecoins.llama.fi/stablecoincharts/all?stablecoin=1 | 同上，USDT |
| defillama_usdc.json | https://stablecoins.llama.fi/stablecoincharts/all?stablecoin=2 | 同上，USDC |
| fng.json | https://api.alternative.me/fng/?limit=130&format=json | 最近 6 日 |
| binance_klines.json | https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=130 | 最近 6 根日 K |
| binance_funding.json | https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=1000 | 最近 15 筆結算費率 |
| bybit_kline.json | https://api.bybit.com/v5/market/kline?category=linear&symbol=BTCUSDT&interval=D&limit=200 | 最近 6 根日 K |
| bybit_funding.json | https://api.bybit.com/v5/market/funding/history?category=linear&symbol=BTCUSDT&limit=200 | 最近 15 筆結算費率 |

## Yahoo Finance 測試資料

2026-12-13 10:26 UTC 錄製 `https://query1.finance.yahoo.com/v8/finance/chart/<ticker>?range=1y&interval=1d&events=div,splits`。9 檔各 251 根日線，含 BIZD 與 ARCC 配息。完整回應只放在已忽略的 `raw/yahoo_chart_<ticker>.json`，時間記在同目錄的 `RECORDED_AT.txt`。不得加入版本控制。

離線整合測試在錄製檔齊備時額外驗證這批回應。乾淨 checkout 使用 `tests/macro_fixture.py` 產生確定性的合成測試資料，涵蓋至少 200 根定稿日線與 260 個日曆日。錯誤、同日多筆配息與分割均用合成案例，不連線。
