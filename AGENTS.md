# AGENTS.md — 專案共用開發規範（範本）

> 本檔案放在 repo 根目錄，供 Codex、Claude Code、Antigravity（`agy`）與 Grok Build 共用。
> 若 repo 內有 `CLAUDE.md`，只需寫一行 `@AGENTS.md` 引入本檔，避免重複維護。

## 1. 專案概覽
- **專案目標**：Crypto Capital Flow & Market Health Dashboard — 追蹤 BTC 現貨 ETF 每日淨流入／出、穩定幣每日淨流入／出（含 USDT／USDC／Others 拆分）、恐懼貪婪指數與少數健康度指標，含 30 日滾動淨值，每日更新；簡潔好看、支援 Dark Mode 開關。
- **主要技術棧**：Python 3.13、requests、BeautifulSoup（內建 html.parser）、pytest、靜態 HTML／CSS／JavaScript、本地 ECharts 6.1.0。
- **目錄結構**：`DATA_SOURCES.md`（已驗證資料來源）、`PLAN.md`（計畫）、`PLAN_REVIEW.md`（計畫審查）；另有 `src/flowdash/`（資料管線）、`site/`（靜態儀表板）、`tests/`（離線測試）、`scripts/`（每日更新）。

## 2. 常用指令
- 新環境以 `python3.13 -m venv .venv && .venv/bin/python -m pip install -r requirements.lock` 建立虛擬環境並安裝依賴。
- 從 repo 根目錄執行 `PYTHONPATH=src .venv/bin/python -m flowdash backfill --days 130` 回補市場資料。
- 日常更新可在 repo 根目錄執行 `PYTHONPATH=src .venv/bin/python -m flowdash update`，或從任意工作目錄以 `scripts/daily_update.sh` 的絕對路徑執行更新與 build。
- 在 repo 根目錄使用 `PYTHONPATH=src .venv/bin/python -m flowdash build` 離線產生儀表板。
- 離線測試使用 `.venv/bin/pytest -q`。
- 本機預覽使用 `.venv/bin/python -m http.server 8000 --bind 127.0.0.1 -d site`。

## 3. 工作流程規範
- **計畫落檔**：實作前先依需求產生或更新 `PLAN.md`，列出具體步驟與驗收條件。
- **分段實作與測試**：每完成一個段落就跑一次測試；遇到測試失敗先修好再往下走，不要跳過。
- **變更聚焦**：只修改與當前任務直接相關的檔案，不順手大規模重排無關程式碼。
- **回報格式**：完成後提供精簡摘要（改了哪些檔案、怎麼驗證、測試結果、未解風險）。

## 4. 程式碼與溝通風格
- 註解與文件若使用中文，採台灣繁體中文，中英文／數字間加半形空格。
- 優先寫清楚、好維護的程式碼，避免過度抽象；新增功能或修 bug 原則上需補對應測試。

## 5. 安全與禁區（嚴格遵守）
- **絕不寫入機密**：禁止將 API key、token、密碼、憑證或個資寫入程式碼、git commit、log 或明文設定檔；一律使用環境變數或本地 `.env`（且 `.env` 必須在 `.gitignore` 內）。
- **禁止破壞性操作**：未經人工明確同意，禁止 `git push --force`、清空或重設正式資料庫、刪除大量檔案、或對外發佈／付費操作。
- **不可動範圍**：無（新專案）；`data/` 下的歷史資料不得手動改寫，只能由更新腳本冪等寫入

## 6. 擁有者背景與金融工具安全規則（Alex 的專案一律適用）
- **擁有者背景**：Alex 是 PM（有基本程式與前端經驗）；side project 以台股／美股／加密貨幣投資、套利工具與回測為主，牽涉真金白銀，安全與資料正確性優先於功能與速度。
- **預設唯讀**：預設只做唯讀、分析、模擬（paper／backtest）。**絕不下真實訂單、不移動資金**；絕不在程式碼、repo、log 中儲存錢包私鑰、助記詞或交易所 API secret（若未來真需要交易所唯讀 key，只放環境變數／vault，且必須是無提款、無交易權限的 key，並先經 Alex 同意）。
- **資料誠信**：
  - 每個資料來源都要在文件中記錄：來源 URL、時區（UTC 或 Asia/Taipei）、單位（USD／BTC／份額）、更新頻率與計算定義。
  - 滾動視窗須明講是「日曆日（calendar-day）」還是「交易日（trading-day）」。
  - **不得默默編造、補值或內插缺漏的市場資料**；缺漏要明確標示（例如 null＋UI 提示／freshness badge），並在報告中說明。
  - 測試 fixture 必須標明為測試資料，不得把虛構資料當作真實結果呈現。
- **對外請求**：只打公開免金鑰的唯讀 API，加上 timeout／重試／退避，不暴力輪詢；遵守各來源使用條款。
