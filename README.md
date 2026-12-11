# Crypto Capital Flow & Market Health Dashboard

每日追蹤美國 BTC 現貨 ETF 淨流量、穩定幣流通量變化、恐懼貪婪指數、BTC 價格與永續資金費率。瀏覽器呈現最近 90 個日曆日，支援淺色與深色主題。Python 處理資料擷取、驗證與計算，前端使用本地 ECharts。

## 本機預覽

從 repo 根目錄執行。已有專案的 Python 3.13 虛擬環境時，可直接執行 build。

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
```

從公開來源建立市場歷史，再產生儀表板。首次建議回補 130 個日曆日。

```bash
PYTHONPATH=src .venv/bin/python -m flowdash backfill --days 130
PYTHONPATH=src .venv/bin/python -m flowdash build
.venv/bin/python -m http.server 8000 --bind 127.0.0.1 -d site
```

若虛擬環境已備妥 pip 與 setuptools 建置工具，可在 repo 根目錄離線執行 `.venv/bin/python -m pip install --no-index --no-build-isolation --no-deps -e .`。安裝後可從任意工作目錄以虛擬環境 Python 的絕對路徑執行 `-m flowdash`。

在瀏覽器開啟 [本機預覽](http://127.0.0.1:8000)。已有 `data/*.json` 時可離線執行 build 與預覽。首次離線 build 會產生空資料頁，測試 fixture 不會進入網站產物。

## 每日更新

由 Linux box 在 Asia/Taipei 13:30 與 22:00 執行 repo 中的 `scripts/daily_update.sh`。排程環境請設為 Asia/Taipei，腳本可從任意工作目錄啟動。22:00 輪次涵蓋冬令期間的 ETF 結算閘門。

```bash
scripts/daily_update.sh
```

單一來源失敗會保留上一次資料，其他來源仍可更新，腳本會繼續 build。任一階段失敗會回傳非零退出碼。更新狀態與修正摘要寫入 `site/data/status.json`，執行 log 寫入 `logs/YYYY-MM-DD.log`，保留 30 天。macOS 若有 `osascript`，會另外顯示失敗通知。

`data/*.json` 保存正規化的來源資料。穩定幣口徑跳變會將舊檔備份至 `data/snapshots/<UTC 日期>/`，再以同一批回應更新整段資料。Farside 和 DeFiLlama 保留全歷史，FNG 固定抓最近 130 筆，價格與資金費率按可用範圍回補。同源資金費率修正採最近 72 小時。備援以完整 UTC 日換源，當日須在視窗內且備援涵蓋既有結算時間。

## 資料口徑

ETF 使用美東交易日。其餘來源使用 UTC 日，頁首時間顯示 Asia/Taipei。ETF 30D 加總 30 個日曆日窗口內全部已定稿的交易日。穩定幣 30D 使用當日與 30 日前流通量差，期間須有連續資料。BTC 價格備援採 Bybit 永續合約，與 Binance 現貨可能有基差。來源、單位與更新規則見 [DATA_SOURCES.md](DATA_SOURCES.md)。

本頁為公開資料的整理與代理指標，非投資建議；資料可能延遲、修正或有誤，請自行查證。

## 測試與依賴

```bash
.venv/bin/pytest -q
```

測試以裁切的錄製回應和明確標記的合成資料執行，HTTP 皆為 mock。前端 JavaScript 回歸測試使用本機 Node.js。`requirements.in` 列出直接依賴，`requirements.lock` 鎖定 Python 3.13 環境的完整版本。

`site/vendor/echarts.min.js` 為 Apache ECharts **6.1.0**，取自 [npm 套件](https://registry.npmjs.org/echarts/-/echarts-6.1.0.tgz) 的 `package/dist/echarts.min.js`。

SHA-256 為 `b66b25aeb4df84e33199dc21694014d336d222cbd9deb0e5a7c14bd6aa0d0fd0`。
