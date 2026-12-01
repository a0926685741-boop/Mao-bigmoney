# Mao-bigmoney

台股波段權證用的個人工具。資料由 GitHub Actions 自動更新，網站放在 GitHub Pages：
https://a0926685741-boop.github.io/Mao-bigmoney/

原則：網站只呈現事實、判斷自己做；數字盡量用兩個來源核對；條件與門檻都放在 `rules.json`，不寫死在程式裡；**金鑰一律放 GitHub Secrets，不寫進任何檔案**（這個 repo 是公開的）。

## 網頁

| 檔案 | 用途 |
|---|---|
| `index.html` | 監盤首頁與個股頁：K 線、壓力支撐、停損停利、散戶體溫計、釘選 |
| `screener.html` | 選股：週K潛伏與進場條件，必要／加分／忽略可切換，預設值讀 `rules.json` |
| `perf.html` | 成效紀錄：選股結果 5 日、20 日後的報酬，二日效率準則，各條件有沒有用，夜盤劇本驗證 |
| `warrant.html` | 權證查詢與排行：IV、Delta、槓桿、差槓比 |
| `premarket.html` | 盤前摘要：美股、夜盤、外資期貨、匯率、融資、釘選股、新聞 |

## 設定檔

| 檔案 | 內容 |
|---|---|
| `rules.json` | 所有條件與門檻：選股模式、回測天數、二日效率準則、移動停利、夜盤劇本門檻 |
| `pool.txt` | 股票池，一行一檔，可寫代號或名稱 |
| `watch.txt` | 釘選股與持股（盤前摘要、每日通知、推播會讀）。持股寫「代號 買進日 [進場價]」，例如 `00631L 2026-11-23` 或 `00631L 2026-11-23 27.0`；沒寫進場價就用買進日收盤價 |

## 自動排程（台灣時間，平日）

| Workflow | 時間 | 程式 | 產出 |
|---|---|---|---|
| `update-data` | 18:30、23:00 | `build_data.py` | `data.json`（個股、籌碼、選股條件） |
| `track` | 19:10、23:40 | `track.py` | `track/picks.csv`、`track/perf.json` |
| `notify` | update-data 跑完後自動接著跑 | `notify.py`、`plan.js` | `track/notify.txt`（盤後通知內容）、`track/plans.json`（交易規劃） |
| `update-chip` | 17:30、21:30 | `chip.py` | `chip.json`（散戶多空比、大盤融資） |
| `update-warrant` | 18:30、20:30 | `warrant.py` | `warrants.json`、`warrant_hist.json` |
| `night` | 05:20、07:30 | `night.py` | `night.json`、`track/night_hist.csv`（夜盤劇本與統計驗證） |
| `premarket` | 07:50、08:20 | `premarket.py` | `premarket.html`、`premarket.json` |
| `update-market` | 每 15 分鐘 | `market.py` | `market.json`（指數小欄位） |

## 成效紀錄怎麼算

- 每天記錄**整個股票池**每一檔、每個條件有沒有命中（不只選中的），所以之後任何條件組合都能事後驗證。
- 報酬：當天收盤買進，N 個交易日後收盤的漲跌，未扣手續費與稅，未還原權息。
- 基準：同一天整個股票池的平均報酬。「贏基準」為正，才代表選股真的有用。
- 樣本少於 `rules.json` 的 `min_samples`（預設 20 筆）時會標「樣本少」。

## 金鑰

`FINMIND_TOKEN`，放在 Settings → Secrets and variables → Actions。Telegram 推播是選用的，要用才設 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`。程式只從環境變數讀，任何檔案都不寫金鑰。

## 夜盤劇本

依「夜盤漲跌、夜盤量佔比、外資夜盤多空淨額」分成 ①🟢順風、②🟡先別追、③🔴逆風、④🔵等低接、⚪訊號弱。門檻在 `rules.json` 的 `night`。

- 日期規則：期交所標「D」的盤後列＝D 日盤之前那一晚。
- 量佔比＝D 夜盤量 ÷（前一交易日日盤量＋D 夜盤量），各月份合計。
- 外資夜盤淨額：期交所「三大法人－區分各期貨契約」盤後交易時段下載，約可回溯 3 年。
- `perf.html` 會統計每種劇本過去照劇本走的比例，並跟「只看夜盤方向」的對照組比較，門檻也會分前後兩段時間交叉驗證。

## 推播與紀律檢核

每天盤後產生一則通知（`track/notify.txt`），由 Claude App 的「盤後通知」排程在 20:40 推播到手機：
- **持股紀律**（watch.txt 有寫買進日的）：停損（用買進價算）、二日效率準則（現股第 2 天收盤漲不到 2% 或虧損就提醒賣出；沒波動但 30分 MA45 扣抵在低價區寬限 1 天）、移動停利（從買進後最高收盤回落 5%）。
- **今日選股前 3 檔**：附交易規劃（停損、T1、風報比，低於 2 標 ⚠️）。交易規劃直接執行 index.html 個股頁的同一套算法，數字跟網頁一致。
- 門檻都在 `rules.json` 的 `efficiency`、`exit`、`push`。

## 回測、差一步、一鍵檢查
- `backtest.py`：用 data.json 每檔約兩年半的日K，把選股條件倒回每一天重算，看 5／20 日後報酬（隔天開盤進、第 N 天收盤出），寫 `track/backtest.json`，成效頁「歷史回測」顯示。每週六 09:17 自動跑（backtest.yml），約 5 分鐘。
- `nearmiss.py`：只差 1 個必要條件的股票，算出「明天收盤落在哪裡就全部通過」；頻寬這種要幾天才會收斂的，改顯示還差多少。盤後通知「差一步」一段、選股頁上方都會顯示，寫 `track/nearmiss.json`。
- 選股頁「一鍵檢查」：輸入代號或名稱，照 5 層（大環境、選股條件、籌碼、交易規劃、紀律）給結論：可考慮／只觀察／不買。
- 頻寬門檻：rules.json 的 `screener.bw_mult`（預設 1.05＝最嚴），回測頁有放寬後的比較。

