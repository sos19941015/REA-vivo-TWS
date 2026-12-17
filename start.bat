@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在啟動 vivo TWS Companion for Windows...
python -m vivo_tws gui %*
if errorlevel 1 (
    echo.
    echo [錯誤] 啟動失敗，請確認已安裝 Python 3.10+ 與相依套件。
    pause
)
