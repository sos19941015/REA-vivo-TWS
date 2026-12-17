# vivo TWS Companion for Windows

基於對官方 Android App（`com.vivo.vivotws` v5.0.2.2.20.0）逆向分析重建的 **Windows 桌面版 vivo / iQOO TWS 耳機管理程式**。支援原生 Windows 藍牙 Classic RFCOMM（Qualcomm GAIA V1/V2 + vivo `0x001B` 協議）、即時音訊編碼與位元率偵測、Windows 10/11 WinRT 被動 BLE 電量廣播監聽，以及原生 Windows 系統匣即時電量圖示。

---

## 功能特色

- **51 款 vivo / iQOO TWS 子型號設定檔**：內嵌從官方 APK 提取的 [`assets/tws_config.json`](assets/tws_config.json) 與各型號左右耳實機圖示（涵蓋 26 個產品機型系列、51 個子型號/配色 ID）。
- **原生 Windows 藍牙傳輸**：
  - 使用 Windows 內建 `BluetoothAPIs.dll` 自動列舉已配對裝置並比對 vivo SDP UUID（`00000837-...`、`8486*`）。
  - 使用 Winsock2 `Ws2_32.dll`（`AF_BTH` / `BTHPROTO_RFCOMM`）依官方順序自動嘗試 `GAIA_MAIN_NEO` → `SPP` → `GAIA_LEGACY` → 通道 1。
  - 支援 WinRT `BluetoothLEAdvertisementWatcher` 被動監聽開盒 BLE Fast Pair 電量廣播。
- **即時音訊編碼與位元率顯示**：
  - 在「連線」分頁即時整合 **耳機 GAIA 協議（`0x0258` / `0x0256`）** 與 **Windows `MMDevices\Audio\Render` / `BthA2dp` 端點格式**。
  - 顯示目前藍牙音訊編碼（`SBC` / `AAC` / `aptX Adaptive` / `aptX Lossless` / `LDAC`）、藍牙傳輸位元率、取樣率、位元深度、聲道與 PCM 串流位元率。
- **完整耳機控制面板**：
  - 即時左耳 / 右耳 / 充電盒電量環、充電中旗標、入耳配戴 / 盒內狀態、韌體版本與序號。
  - **降噪控制**：降噪 / 關閉 / 通透、多段降噪深度（深度 / 均衡 / 輕度 / 智慧動態 / 飛機 / 地鐵 / 辦公）、通透模式（標準 / 人聲增強 / 高通透）、抗風噪。
  - **音效與電競**：DeepX 6 種預設音效、空間音訊（關 / 固定 / 頭部追蹤）、電競低延遲模式、高音質編碼偏好。
  - **觸控與手勢**：左右耳雙擊、長按、三擊、滑動調音量、快捷按鍵設定。
  - **雙裝置連線 (Multipoint)**：主開關、已配對裝置清單檢視、一鍵連線/中斷遠端裝置。
  - **智慧功能**：配戴檢測、開盒自動播放、聽力保護、尋找耳機響鈴、貼合度檢測、耳機改名、系統時間同步。
- **Windows 系統匣圖示**：常駐工作列右下角顯示即時電量提示，右鍵快速切換降噪 / 通透 / 關閉。
- **離線模擬器 + 即時 GAIA 協議除錯控制台**：無需實體耳機即可預覽全部 51 款設定檔並檢視 TX/RX 十六進位封包，也支援自訂發送任意 GAIA 指令。

---

## 音訊編碼與位元率對照表

### 現行編碼代碼（GAIA `0x0258` / `0x0257` / `0x0157`）

| 代碼 | 編碼名稱 | 藍牙傳輸位元率 | 最高規格 | 說明 |
|:---:|---|---|---|---|
| `0` (`0x00`) | **SBC** | `~328 kbps` | `16-bit / 48 kHz` | 基礎標準編碼（或耳機高音質關閉） |
| `1` (`0x01`) | **aptX Adaptive** | `279–860 kbps`（動態） | `24-bit / 96 kHz` | 高通自適應編碼 |
| `2` (`0x02`) | **aptX Lossless** | `最高 1200 kbps`（無損） | `16-bit / 44.1 kHz` | CD 級無損（Snapdragon Sound） |
| `3` (`0x03`) | **LDAC** | `330 / 660 / 990 kbps` | `24-bit / 96 kHz` | Sony 高解析編碼 |
| `4` (`0x04`) | **AAC** | `~256 kbps` | `16-bit / 48 kHz` | Windows 10 2004+ / Win 11 預設啟用 |

### 支援編碼位元遮罩（GAIA `0x0256`）

| Bit | 遮罩值 | 支援編碼 |
|:---:|:---:|---|
| 基準 | — | `SBC`（必備） |
| `bit 1` | `0x02` | `AAC` |
| `bit 2` | `0x04` | `LDAC` |
| `bit 3` | `0x08` | `aptX Adaptive / Lossless` |

> 雙來源偵測（耳機 `0x0258` 優先、未連 RFCOMM 時自動由 Windows `MMDevices\Audio\Render` + `BthA2dp` / `Alternative A2DP Driver` 讀取取樣率、位元深度與 PCM 位元率）之完整底層格式請參閱 [`PROTOCOL.md`](PROTOCOL.md#5-音訊編碼與位元率規格對照表gaia--windows-a2dp)。

---

## 支援的 51 款 vivo / iQOO TWS 型號設定檔總覽

下表將 [`assets/tws_config.json`](assets/tws_config.json) 中的 **51 筆子型號設定檔** 依 26 個產品機型系列整理（同一機型的多個 Model ID 對應不同配色與實機圖示）；逐一列出全部 51 筆欄位與功能等級定義的完整對照表請見 [`PROTOCOL.md` 第 7 節](PROTOCOL.md#7-51-款-vivo--iqoo-tws-完整型號設定檔對照表assetstws_configjson)。

| # | 機型名稱 | 子型號/配色數 | Model ID (Dec / Hex) | 專案代號 | 降噪等級 | 音效等級 | 觸控等級 | 特色功能 |
|---:|---|---:|---|---|---:|---:|---:|---|
| 1 | vivo TWS 1 | 2 | `0` (`0x00`)、`1` (`0x01`) | `—` | 0 | 0 | 1 | 配戴檢測 |
| 2 | vivo TWS Neo | 2 | `16` (`0x10`)、`17` (`0x11`) | `—` | 0 | 1 | 1 | 配戴檢測 |
| 3 | vivo TWS 2 | 2 | `28` (`0x1C`)、`29` (`0x1D`) | `—` | 1 | 1 | 3 | ANC v1、配戴檢測、貼合度檢測 |
| 4 | vivo TWS 2e | 2 | `32` (`0x20`)、`33` (`0x21`) | `—` | 0 | 1 | 2 | 貼合度檢測 |
| 5 | vivo TWS Air | 2 | `48` (`0x30`)、`49` (`0x31`) | `DPD2135A` | 0 | 1 | 2 | 貼合度檢測 |
| 6 | vivo TWS 3 | 2 | `60` (`0x3C`)、`61` (`0x3D`) | `DPD2205A` | 2 | 1 | 3 | ANC v2、抗風噪、耳道定製、配戴檢測、貼合度檢測 |
| 7 | vivo TWS 3 Pro | 2 | `64` (`0x40`)、`65` (`0x41`) | `DPD2206A` | 3 | 1 | 3 | ANC v3、抗風噪、耳道定製、體溫偵測、配戴檢測、貼合度檢測 |
| 8 | iQOO TWS Air | 2 | `68` (`0x44`)、`69` (`0x45`) | `DPD2135A` | 0 | 2 | 2 | 貼合度檢測 |
| 9 | vivo TWS Air Pro | 2 | `72` (`0x48`)、`73` (`0x49`) | `DPD2220` | 4 | 1 | 2 | ANC v4、抗風噪、無通透、配戴檢測 |
| 10 | vivo TWS A1 Pro | 2 | `76` (`0x4C`)、`77` (`0x4D`) | `DPD2220` | 4 | 3 | 2 | ANC v4、抗風噪、無通透、配戴檢測 |
| 11 | vivo TWS A1 | 2 | `80` (`0x50`)、`81` (`0x51`) | `DPD2135A` | 0 | 3 | 2 | 貼合度檢測 |
| 12 | iQOO TWS Air Pro | 2 | `84` (`0x54`)、`85` (`0x55`) | `DPD2220` | 4 | 2 | 2 | ANC v4、抗風噪、無通透、配戴檢測 |
| 13 | vivo TWS X1 | 2 | `88` (`0x58`)、`89` (`0x59`) | `DPD2205B` | 2 | 3 | 3 | ANC v2、抗風噪、耳道定製、配戴檢測、貼合度檢測 |
| 14 | iQOO TWS 1 | 3 | `96` (`0x60`)、`97` (`0x61`)、`98` (`0x62`) | `DPD2205C` | 2 | 2 | 3 | ANC v2、抗風噪、耳道定製、配戴檢測、貼合度檢測 |
| 15 | vivo TWS Air2 | 2 | `100` (`0x64`)、`101` (`0x65`) | `DPD2313AB` | 0 | 4 | 2 | 基礎功能 |
| 16 | vivo TWS A2 | 1 | `104` (`0x68`) | `DPD2313AC` | 0 | 6 | 2 | 基礎功能 |
| 17 | iQOO TWS Air2 | 2 | `108` (`0x6C`)、`109` (`0x6D`) | `DPD2313B` | 0 | 5 | 2 | 基礎功能 |
| 18 | vivo TWS 3e | 2 | `112` (`0x70`)、`113` (`0x71`) | `DPD2321A` | 4 | 4 | 2 | ANC v4、抗風噪、配戴檢測 |
| 19 | iQOO TWS 1e | 2 | `116` (`0x74`)、`117` (`0x75`) | `DPD2321B` | 4 | 5 | 2 | ANC v4、抗風噪、配戴檢測 |
| 20 | vivo TWS 4 | 2 | `120` (`0x78`)、`121` (`0x79`) | `DPD2327A` | 5 | 4 | 4 | ANC v5、耳道定製、低延遲電競、聽力保護 v1、配戴檢測、貼合度檢測 |
| 21 | iQOO TWS 2 | 2 | `124` (`0x7C`)、`125` (`0x7D`) | `DPD2327B` | 5 | 5 | 4 | ANC v5、耳道定製、低延遲電競、聽力保護 v1、配戴檢測、貼合度檢測 |
| 22 | vivo TWS 4 Hi-Fi | 2 | `128` (`0x80`)、`129` (`0x81`) | `DPD2328A` | 5 | 4 | 4 | ANC v5、耳道定製、低延遲電競、聽力保護 v1、配戴檢測、貼合度檢測 |
| 23 | vivo TWS 3i | 2 | `132` (`0x84`)、`133` (`0x85`) | `DPD2407A` | 0 | 4 | 2 | 聽力保護 v2 |
| 24 | iQOO TWS 1i | 2 | `136` (`0x88`)、`137` (`0x89`) | `DPD2407B` | 0 | 5 | 2 | 聽力保護 v2 |
| 25 | vivo TWS A3 | 1 | `140` (`0x8C`) | `DPD2407AB` | 0 | 6 | 2 | 聽力保護 v2 |
| 26 | vivo TWS 3i 长续航 | 2 | `144` (`0x90`)、`145` (`0x91`) | `DPD2407AC` | 0 | 4 | 2 | 聽力保護 v2 |

---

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
3. 協議、音訊編碼對照表與 51 款型號完整規格請參閱 [`PROTOCOL.md`](PROTOCOL.md)。
