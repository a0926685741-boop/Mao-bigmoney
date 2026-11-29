# Mao-bigmoney

台股波段權證用的個人工具。資料由 GitHub Actions 自動更新，網站放在 GitHub Pages：
https://a0926685741-boop.github.io/Mao-bigmoney/

原則：網站只呈現事實、判斷自己做；數字盡量用兩個來源核對；條件與門檻都放在 `rules.json`，不寫死在程式裡；**金鑰一律放 GitHub Secrets，不寫進任何檔案**（這個 repo 是公開的）。

## 網頁

| 檔案 | 用途 |
|---|---|
| `index.html` | 監盤首頁與個股頁：K 線、壓力支撐、停損停利、散戶體溫計、釘選 |
| `screener.html` | 選股：週K潛伏與進場條件，必要／加分／忽略可切換，預設值讀 `rules.json` |
| `perf.html` | 成效紀錄：選股結果 5 日、20 日後的報酬，二日效率準則，各條件有沒有用 |
| `warrant.html` | 權證查詢與排行：IV、Delta、槓桿、差槓比 |
| `premarket.html` | 盤前摘要：美股、夜盤、外資期貨、匯率、融資、釘選股、新聞 |

## 設定檔

| 檔案 | 內容 |
|---|---|
| `rules.json` | 所有條件與門檻：選股模式、回測天數、二日效率準則、移動停利、夜盤劇本門檻 |
| `pool.txt` | 股票池，一行一檔，可寫代號或名稱 |
| `watch.txt` | 釘選股（盤前摘要與每日通知會讀），可在代號後面加買進日，例如 `00631L 2026-11-23` |

## 自動排程（台灣時間，平日）

| Workflow | 時間 | 程式 | 產出 |
|---|---|---|---|
| `update-data` | 18:30、23:00 | `build_data.py` | `data.json`（個股、籌碼、選股條件） |
| `track` | 19:10、23:40 | `track.py` | `track/picks.csv`、`track/perf.json` |
| `update-chip` | 17:30、21:30 | `chip.py` | `chip.json`（散戶多空比、大盤融資） |
| `update-warrant` | 18:30、20:30 | `warrant.py` | `warrants.json`、`warrant_hist.json` |
| `premarket` | 07:50、08:20 | 寫在 workflow 裡 | `premarket.html`、`premarket.json` |
| `update-market` | 每 15 分鐘 | `market.py` | `market.json`（指數小欄位） |
| `probe-night` | 只能手動 | `probe_night.py` | `probe_night.txt`（一次性探測，確認後刪除） |

## 成效紀錄怎麼算

- 每天記錄**整個股票池**每一檔、每個條件有沒有命中（不只選中的），所以之後任何條件組合都能事後驗證。
- 報酬：當天收盤買進，N 個交易日後收盤的漲跌，未扣手續費與稅，未還原權息。
- 基準：同一天整個股票池的平均報酬。「贏基準」為正，才代表選股真的有用。
- 樣本少於 `rules.json` 的 `min_samples`（預設 20 筆）時會標「樣本少」。

## 金鑰

只有一個：`FINMIND_TOKEN`，放在 Settings → Secrets and variables → Actions。之後加 Telegram 推播時，`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` 也放同一個地方。
