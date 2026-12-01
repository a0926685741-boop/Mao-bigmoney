@echo off
chcp 65001 >nul
REM Mao 盤中監控：每次啟動先從 GitHub 更新 live.py，再開始監控。推播主題放在環境變數 NTFY_TOPIC（用 setx 設定，不要寫在這裡）
cd /d %~dp0
curl -s -f -o live.py.new https://raw.githubusercontent.com/a0926685741-boop/Mao-bigmoney/main/live.py && move /y live.py.new live.py >nul
python live.py %*
