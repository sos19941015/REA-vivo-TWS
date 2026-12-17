# vivo TWS Companion for Windows

基於對官方 Android App (`com.vivo.vivotws` v5.0.2.2.20.0) 逆向分析重建的 **Windows 桌面版 vivo / iQOO TWS 耳機管理程式**。支援原生 Windows 藍牙 Classic RFCOMM (Qualcomm GAIA V1/V2 + vivo `0x001B` 協議)、Windows 10/11 WinRT 被動 BLE 電量廣播監聽，以及原生 Windows 系統匣即時電量圖示。

## 功能特色

- **51 款 vivo / iQOO TWS 型號支援**：直接內嵌從 APK 提取的 `assets/tws_config.json` 與各型號左右耳實機圖示（涵蓋 vivo TWS 1 / Neo / 2 / 2e / Air / Air Pro / 3 / 3 Pro / 3e / 3i / 4 / 4 Hi-Fi 及 iQOO TWS 1 / 1e / 1i / 2 / Air / Air2 等）。
- **原生 Windows 藍牙傳輸**：
  - 使用 Windows 內建 `BluetoothAPIs.dll` 自動列舉已配對裝置並比對 vivo SDP UUID（`00000837-...`、`8486*`）。
  - 使用 Winsock2 `Ws2_32.dll` (`AF_BTH` / `BTHPROTO_RFCOMM`) 依官方順序自動嘗試 `GAIA_MAIN_NEO` → `SPP` → `GAIA_LEGACY` → 通道 1。
  - 支援 WinRT `BluetoothLEAdvertisementWatcher` 被動監聽開盒 BLE Fast Pair 電量廣播。
- **即時音訊編碼與位元率顯示**：在「連線」分頁即時整合耳機 GAIA 協議（`0x0258` / `0x0256`）與 Windows `MMDevices\Audio\Render` / `BthA2dp` 端點資訊，顯示目前使用的藍牙編碼（SBC / AAC / aptX Adaptive / aptX Lossless / LDAC）、藍牙位元率、取樣率、位元深度與 PCM 串流位元率。
- **完整耳機控制面板**：
  - 即時左耳 / 右耳 / 充電盒電量環、充電中旗標、入耳配戴 / 盒內狀態、韌體版本與序號。
  - **降噪控制**：降噪 / 關閉 / 通透、多段降噪深度（深度 / 均衡 / 輕度 / 智慧動態 / 飛機 / 地鐵）、通透模式（標準 / 人聲增強 / 高通透）、抗風噪。
  - **音效與電競**：DeepX 6 種預設音效、空間音訊（關 / 固定 / 頭部追蹤）、電競低延遲模式、高音質編碼偏好。
  - **觸控與手勢**：左右耳雙擊、長按、三擊、滑動調音量、快捷按鍵設定。
  - **雙裝置連線 (Multipoint)**：主開關、已配對裝置清單檢視、一鍵連線/中斷遠端裝置。
  - **智慧功能**：配戴檢測、開盒自動播放、聽力保護、尋找耳機響鈴、貼合度檢測、耳機改名、系統時間同步。
- **Windows 系統匣圖示**：常駐工作列右下角顯示即時電量提示，右鍵快速切換降噪 / 通透 / 關閉。
- **離線模擬器 + 即時 GAIA 協議除錯控制台**：無需實體耳機即可預覽所有 51 款型號並檢視 TX/RX 十六進位封包，也支援自訂發送任意 GAIA 指令。

## 安裝相依套件

需要 Python 3.10+（Windows 10 / 11）：

```powershell
pip install -r requirements.txt
```

## 快速啟動

1. **一鍵啟動桌面版（推薦）**：雙擊 [`start.bat`](start.bat)，或在終端執行：
   ```powershell
   python -m vivo_tws
   ```
   程式會自動開啟獨立的 Windows App 視窗（使用系統內建 Edge App 模式），並在工作列右下角顯示系統匣圖示。

2. **以模擬器模式啟動（免實體耳機體驗）**：
   ```powershell
   python -m vivo_tws gui --simulator
   ```

3. **命令列 (CLI) 工具**：
   ```powershell
   python -m vivo_tws scan                 # 掃描 Windows 已配對裝置與 vivo SDP UUID
   python -m vivo_tws ble-scan             # 監聽附近 vivo BLE Fast Pair 開盒廣播
   python -m vivo_tws models               # 列出全部 51 款支援型號
   python -m vivo_tws status               # 連線並印出耳機電量與狀態
   python -m vivo_tws anc anc --depth deep # 開啟深度降噪
   python -m vivo_tws anc trans            # 切換至通透模式
   python -m vivo_tws eq bass              # 切換超重低音 EQ
   python -m vivo_tws gaming on            # 開啟電競低延遲
   python -m vivo_tws ring on              # 尋找耳機響鈴
   python -m vivo_tws raw 0x0207           # 傳送自訂 GAIA 指令
   ```

## 使用實體耳機前注意事項

1. 請先透過「Windows 設定 → 藍牙與裝置」配對並連線您的 vivo / iQOO 耳機（確保已建立音訊連線且耳機不在關蓋盒內）。
2. 若自動連線無法開啟 RFCOMM 通道，請在「連線」分頁使用「手動連線」輸入 MAC 並指定通道，或於「協議日誌」檢查耳機回傳的 ACK 狀態碼。
3. 協議完整細節請參閱 [`PROTOCOL.md`](PROTOCOL.md)。
