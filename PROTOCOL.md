# vivo / iQOO TWS 藍牙協議逆向工程規格書 (PROTOCOL.md)

本文件依據對 `base.apk`（`com.vivo.vivotws`，`versionName = 5.0.2.2.20.0`，SHA-256：`868591800a3191508c3289a8f00cbe04120f5462283ed339548e54d855fc1638`）之靜態逆向工程，以及 Windows 11 實機 A2DP 音訊端點驗證整理而成。

- **REA Evidence IDs：**
  - Artifact Root：`ev_c800303144cc99750f7f2dda032883a7d6e29718f992d0977c50a20dad60e52b`
  - Artifact Summary：`ev_42bc58bc5850d9ef479788d961caf1a45f99a2fd6368574406dedb0a8a77c51d`
  - Artifact Inventory：`ev_a6a848c9bc7e7d1b87d941bbb883a879fb1bdeba99e3f129ab2388ed6d776b80`

> **分析性質與驗證聲明**
> - 本文所有傳輸層 UUID、GAIA 封包結構、Vendor ID、指令碼（Opcode）、編碼索引/位元遮罩、BLE 廣播格式與 51 款耳機設定檔，皆直接取自 APK Dalvik 位元組碼（`classes.dex`、`classes2.dex`、`classes3.dex`）、`resources.arsc` 與 `assets/tws_config.json` 之靜態逆向觀測。
> - Windows A2DP 端點與 `WAVEFORMATEXTENSIBLE` 讀取邏輯已於 Windows 11 搭配實機 **`vivo TWS 4`**（`Microsoft Bluetooth A2DP`、`AAC`、`48 kHz / 16-bit / 立體聲 / PCM 1536 kbps`）驗證完成；GAIA RFCOMM 指令與封包編解碼皆已通過離線模擬器單元測試（`tests/test_protocol.py`），程式內建「協議日誌 / 自訂封包控制台」供實機連線時即時檢視 TX/RX 封包與 ACK 狀態。

---

## 目錄

1. [原生函式庫 (`.so`) 稽核結論](#1-原生函式庫-so-稽核結論)
2. [傳輸層 (Bluetooth Classic RFCOMM & SDP)](#2-傳輸層-bluetooth-classic-rfcomm--sdp)
3. [GAIA V1/V2 封包格式與握手流程](#3-gaia-v1v2-封包格式與握手流程)
4. [vivo Vendor (`0x001B`) 完整指令對照表](#4-vivo-vendor-0x001b-完整指令對照表)
5. [音訊編碼與位元率規格對照表（GAIA + Windows A2DP）](#5-音訊編碼與位元率規格對照表gaia--windows-a2dp)
6. [BLE Fast Pair 廣播封包格式](#6-ble-fast-pair-廣播封包格式)
7. [51 款 vivo / iQOO TWS 完整型號設定檔對照表（`assets/tws_config.json`）](#7-51-款-vivo--iqoo-tws-完整型號設定檔對照表assetstws_configjson)

---

## 1. 原生函式庫 (`.so`) 稽核結論

透過掃描所有 3 個 DEX 檔案中的 `native` 方法（`ACC_NATIVE = 0x100`），確認 APK 內的 7 組 `.so`（arm64-v8a / armeabi-v7a）**完全未參與藍牙 GAIA 控制協議或封包加解密**：

| 函式庫 | 對應 Java 類別 | 用途 |
|---|---|---|
| `libglide-webp.so` | `com.bumptech.glide.integration.webp.*` | WebP 圖片解碼 |
| `libSbcLibWrapper.so` | `com.qualcomm.qti.libraries.assistant.AssistantManager` | Qualcomm 語音助手 SBC 音訊解碼 |
| `libmmkv.so` | `com.tencent.mmkv.MMKV` | 本機 Key-Value 儲存 |
| `libnative-vafx.so` | `com.vivo.audiofx.earadaptor.utils.{EAParamsCalc, RMSUtil, SineGenUtil}` | 耳道定製音效計算與正弦波產生 |
| `libvivo_account_wave.so` | `com.vivo.md5.Wave` | vivo 帳號雜湊 |
| `libvivoseckey.so` | `com.vivo.seckeysdk.utils.SDKCipherNative` | vivo 雲端/帳號加密 SDK |
| `libvcode_ac.so` | vivo VCode 統計 SDK | 遙測分析 |

**結論：** vivo TWS 藍牙控制協議為 **100% 純 Java、無加密明文** 的 Qualcomm GAIA V1/V2 over Bluetooth Classic RFCOMM。

---

## 2. 傳輸層 (Bluetooth Classic RFCOMM & SDP)

### 2.1 RFCOMM 連線優先順序（`LR1/d.b`, `LR1/e`, `LQ1/d`）
Android 使用 `BluetoothDevice.createInsecureRfcommSocketToServiceRecord(uuid)`（失敗時透過反射 `createRfcommSocket(1)`）；Windows 版使用 Winsock2 `Ws2_32.dll`（`AF_BTH = 32` / `BTHPROTO_RFCOMM = 3`、`SOCKADDR_BTH` 固定 30 bytes），依以下順序自動嘗試：

1. `GAIA_MAIN_NEO`：`00000837-D102-11E1-9B23-00025B00A5A5`（位元組反轉相容：`a5a5005b-0200-239b-e111-02d137080000`）
2. `GAIA_TRANSPORT_DEFAULT` (SPP)：`00001101-0000-1000-8000-00805F9B34FB`
3. `GAIA_TRANSPORT_LEGACY` (GAIA)：`00001107-D102-11E1-9B23-00025B00A5A5`
4. Fallback：直接指定 RFCOMM 通道 `1`

### 2.2 裝置辨識 SDP UUID（`LT5/i`, `Lc3/D`）
符合下列任一 SDP UUID 即辨識為 vivo / iQOO 耳機：
- `8486eb03-d102-11e1-9b23-00025b00a5a5`
- `8486eb04-d102-11e1-9b23-00025b00a5a5`
- `8486ffff-d102-11e1-9b23-00025b00a5a5`（運動耳機）
- `00000837-d102-11e1-9b23-00025b00a5a5`
- 或任一以 `8486` 開頭之 UUID（含反轉位元組序）。

### 2.3 BLE GATT（`Lo4/h`, `Lo4/m`）
`GattManager` 僅用於 vivo 帳號 Fast Pair 快速配對與 `createBond`（封包格式 `0xFF 0x55 len cmd payload`），**非**耳機日常設定與控制通道。

---

## 3. GAIA V1/V2 封包格式與握手流程

來源類別：`LX1/e`, `LX1/c`, `LX1/f`, `LY1/b`, `La2/b`。所有多位元組整數皆為 **Big-Endian**；預設 `version = 0x01`、`useChecksum = false`。

```text
Offset  Size   Field        Description
0       1      SOF          固定 0xFF
1       1      Version      預設 0x01（>= 0x04 支援 16-bit 長度延伸）
2       1      Flags        bit 0 (0x01) = XOR 校驗碼；bit 1 (0x02) = 16-bit payload_len
3       1(or2) PayloadLen   僅計算 Payload 長度（不含 Vendor 2B + Command 2B）
4..5    2      VendorID     u16 BE：0x001B = vivo，0x000A = Qualcomm
6..7    2      CommandID    u16 BE：bit 15 (0x8000) = ACK 旗標；bits 14..0 = Opcode
8..     N      Payload      N bytes（ACK 封包時 payload[0] 為狀態碼）
end     0(or1) Checksum     若 flags & 0x01，為前面所有位元組之 XOR
```

### 3.1 ACK 狀態碼（`La2/a`，位於 ACK `payload[0]`）

| 狀態碼 | 常數名稱 | 說明 |
|:---:|---|---|
| `0x00` | `SUCCESS` | 指令執行成功 |
| `0x01` | `COMMAND_NOT_SUPPORTED` | 耳機不支援此 Opcode |
| `0x02` | `NOT_AUTHENTICATED` | 未認證 |
| `0x03` | `INSUFFICIENT_RESOURCES` | 資源不足 |
| `0x04` | `AUTHENTICATING` | 認證中 |
| `0x05` | `INVALID_PARAMETER` | 參數無效 |
| `0x06` | `INCORRECT_STATE` | 耳機目前狀態不允許（例如未配戴或單耳連線） |
| `0x07` | `IN_PROGRESS` | 處理中 |

### 3.2 初始握手與狀態同步流程（`LV1/c`, `Ld2/b`, `LP3/e.f`）
1. RFCOMM 連線建立後，先傳送 Qualcomm `GET_API_VERSION`：
   - TX：`FF 01 00 00 00 0A 03 00`
   - RX ACK：`vendor=0x000A, cmd=0x8300, payload=[0x00, protoVer, apiMajor, apiMinor]`
2. 握手完成後，依序查詢狀態：`0x0207` → `0x0209` → `0x020D` → `0x020F` → `0x021B` → `0x021C`/`0x021D` → `0x0234` → `0x0215`。
3. 接著依序查詢設定與編碼：`0x0230`, `0x0218`, `0x0239`, `0x0203`, `0x020B`, `0x0251`, `0x025E`, `0x0252`, `0x0256`, `0x0257`, `0x0258`, `0x0202`, `0x0206`, `0x0250`, `0x0231([0x05])`, `0x0231([0x06])`, `0x024C`, `0x0249`。

---

## 4. vivo Vendor (`0x001B`) 完整指令對照表

慣例：`0x01xx` = SET、`0x02xx` = GET（`SET + 0x0100`）。ACK 回應的 `data` 欄位係指 `payload[1..]`（緊接在 `status = 0x00` 之後）。

### 4.1 狀態與裝置資訊（`LP3/c`）
| Opcode | 名稱 | TX Payload | RX ACK Data (`payload[1..]`) |
|:---:|---|---|---|
| `0x0207` | Get Battery | 空 | `[left(i8), right(i8), box(i8), chargeState(u8)]`；`-1(0xFF)` 表示未連線/未知。`chargeState`：`bit0`=左充電、`bit1`=右充電、`bit2`=盒充電（`LH5/d$a$a`） |
| `0x0209` | Get Version & Model | 空 | `[lSw(u16be), lHw(u8), rSw(u16be), rHw(u8), model(u8), boxSw(u8), boxHw(u8), primary?(u8)]`；`model` 對應第 7 節 51 款型號表 |
| `0x020D` | Get Ear State | 空 | `[earState(u8)]`；`bit0`=左在盒內、`bit1`=右在盒內、`bit2`=左配戴中、`bit3`=右配戴中（`LT5/b`） |
| `0x020F` | Get Peer MAC | 空 | `[mac[6]]` |
| `0x0215` | Get Serial Number | 空 | `[sn[18], hwFlags?(u8)]` |
| `0x021B` | Get Project & Platform | 空 | `[projLen, project(utf8), platLen, platform(utf8)]` |
| `0x021C` | Get Features V1 | 空 | `[flags...]` |
| `0x021D` | Get Features V2 | 空 | 重複 `(featureId, version)`：`2`=降噪、`3`=音效、`5`=觸控、`9`=尋找耳機、`12`=空間音訊、`17`=雙裝置、`18`=聽力保護、`20`=抗風噪/快捷鍵、`21`=超清音質 |
| `0x0234` | Call Noise Reduction Support | 空 | `[supported(0/1)]` |

### 4.2 降噪、音效、編碼與智慧設定（`Lr3/c`, `EarbudSettingsFetcher`, `VivoNoiseReductionPreference`）
| SET / GET | 名稱 | Payload 與數值定義 |
|:---:|---|---|
| `0x0130` / `0x0230` | Noise Control | `[mode, depth]` 或 `[mode, depth, transEffect]`<br>- `mode`：`0`=降噪(ANC)、`1`=關閉(Off)、`2`=通透(Transparency)（`mode=3, depth=0` 表示需配戴雙耳錯誤）<br>- `depth`：`0`=標準、`1`=輕度、`2`=深度/通用、`3`=智慧動態、`4`=均衡、`5`=飛機、`6`=地鐵、`7`=辦公<br>- `transEffect`：`1`=標準通透、`2`=人聲增強、`3`=高通透 |
| `0x010C` / `0x020C` | Legacy ANC Mode | `[val(u8)]`（早期型號） |
| `0x015E` / `0x025E` | Wind Noise Reduction | `[0/1]`（抗風噪開關） |
| `0x0118` / `0x0218` | DeepX Audio Effect | `0`=標準、`1`=清澈人聲、`2`=超重低音、`3`=清亮高音、`4`=Monster Sound、`5`=沉浸聽書 |
| `0x0139` / `0x0239` | Spatial Audio | `[switch]` 或 `[switch, mode]`（`0`=關、`1`=固定、`2`=頭部追蹤） |
| `0x0151` / `0x0251` | Low-Latency Gaming | `[0/1]`（電競低延遲模式） |
| `—` / `0x0256` | Get HQ Codec Config | GET 空 → ACK `[mask(u8)]`（支援編碼位元遮罩，詳見第 5.2 節） |
| `0x0157` / `0x0257` | HQ Codec Preference | `[codecCode(u8)]`（使用者偏好的高音質編碼，詳見第 5.1 節） |
| `—` / `0x0258` | Get HQ Codec Current | GET 空 → ACK `[codecCode(u8)]`（耳機目前實際生效的編碼，詳見第 5.1 節） |
| `0x0103` / `0x0203` | Wear Monitor | `[0/1]`（入耳配戴檢測） |
| `0x010B` / `0x020B` | Auto Play | `[0/1]`（開盒/入耳自動播放） |
| `0x0152` / `0x0252` | Hearing Protection | `[0/1]`（聽力保護） |
| `0x0132` / `0x0232` | Fit Test | SET `[start(0/1), reason]`；GET `[status(0=無/2=完成/3=測試中), leftFit(0=良), rightFit(0=良)]` |
| `0x0133` | Rename Earbuds | UTF-8 裝置名稱位元組 |
| `0x0120` / `0x0217` | Find Earbuds Ring | 新機型（`find_earphone >= 2`）用 `0x0120` `[1/0]`；舊機型（`find_earphone == 1`，如 TWS Neo）用 `0x0217` `[1/0]`（`LK0/h.A1`） |
| `0x0509` | Sync DateTime | `[year//100, year%100, month, day, hour, minute, second]` |

### 4.3 觸控與手勢（`Lr3/c`, `resources.arsc`, `LM5/b`）
| SET / GET | 名稱 | Payload 與數值定義 |
|:---:|---|---|
| `0x0102` / `0x0202` | Double Click | SET `[val]`（左耳：`0..6`，右耳：`action \| 0x10`）；GET `[left, right]`<br>動作：`0`=語音助手、`1`=播放/暫停、`2`=上一首、`3`=下一首、`5`=即時翻譯、`6`=無 |
| `0x0131` / `0x0231` | Long / Triple Press | GET `[0x05]`（長按）或 `[0x06]`（三擊）；SET `[type, left, right]`<br>長按：`8`=降噪/關、`9`=通透/關、`10`=降噪/通透、`11`=降噪/關/通透、`255`=無<br>三擊：`3`=語音助手、`5`=翻譯、`6`=上一首、`7`=下一首、`255`=無 |
| `0x0106` / `0x0206` | Volume Slide | `0`=關、`1`=左耳、`2`=右耳、`3`=雙耳 |
| `0x0150` / `0x0250` | Quick Touch Button | `[btnType, bitmask]`；`bit2 (0x04)`=播放暫停、`bit1 (0x02)`=接聽掛斷、`bit0 (0x01)`=拒接來電 |

### 4.4 雙裝置連線 Multipoint（`LH3/a`）
| Opcode | 名稱 | Payload 格式 |
|:---:|---|---|
| `0x024C` | Get Dual Enable | GET 空 → ACK `[enable(0/1)]` |
| `0x014C` | Set Dual Enable | `[hostMac[6], enable(0/1)]` → ACK `payload[7]` 為新狀態 |
| `0x0249` | Get All Devices | 空 → ACK `[count, repeat(mac[6], cod[3], connected(1), nameLen(1), name[nameLen])]` |
| `0x014A` | Set Devices State | `N * 7` bytes：重複 `[mac[6], connectFlag(0/1)]`（本機 Host 固定置於首位且 `flag=1`） |
| `0x024B` | Connect Result Report | `[mac[6], connected(0/1)]` |

---

## 5. 音訊編碼與位元率規格對照表（GAIA + Windows A2DP）

本專案（`vivo_tws/audio_info.py`）整合**耳機韌體 GAIA 即時回報**與 **Windows 音訊端點登錄檔**雙來源，讓使用者不論是否已建立 RFCOMM 通道，皆可在「連線」分頁看見目前音訊編碼、藍牙傳輸位元率與 Windows PCM 輸出格式。

### 5.1 GAIA 編碼代碼對照表（`0x0258` / `0x0257` / `0x0157`）

逆向來源：`EarbudSettingsFetcher`（`receiveHqCurrentCodec` / `receiveHqCodecIndex`）、`Lt5/c.t(I)` 與 `resources.arsc`（`vivo_bluetooth_a2dp_codec_names`）。

| 代碼 (Dec / Hex) | 編碼名稱 | 藍牙無線傳輸位元率 | 最高規格（位元深度 / 取樣率） | APK 處理與說明 |
|:---:|---|---|---|---|
| `0` (`0x00`) | **SBC**（標準 / HQ 關閉） | `~328 kbps` | `16-bit / 48 kHz` | 當耳機回報 `0` 且 Windows 啟用 AAC 時，實際 A2DP 可能跑 AAC 或 SBC（UI 標註 `SBC / AAC (標準)`） |
| `1` (`0x01`) | **aptX Adaptive** | `279–860 kbps`（動態調整） | `24-bit / 96 kHz` | 高通自適應編碼，依射頻環境與低延遲狀態動態調整位元率 |
| `2` (`0x02`) | **aptX Lossless** | `最高 1200 kbps`（無損） | `16-bit / 44.1 kHz` | CD 級無損（Snapdragon Sound）；APK 中 `Lt5/c.t(2)` 對應至 UI 索引 `1` 合併顯示 |
| `3` (`0x03`) | **LDAC** | `330 / 660 / 990 kbps` | `24-bit / 96 kHz` | Sony 高解析藍牙編碼，三段位元率 |
| `4` (`0x04`) | **AAC** | `~256 kbps` | `16-bit / 48 kHz` | Windows 10 2004+ / Windows 11 內建 A2DP 驅動預設啟用 |

> **註：** 耳機透過 `0x0258` 回報的是**現行編碼枚舉值（1 byte）**，韌體並未直接提供即時瞬時 kbps 數值；因此「藍牙位元率」係依編碼規範對照呈現，而「取樣率 / 位元深度 / PCM 位元率」則由 Windows 音訊端點實時解析。

### 5.2 GAIA 支援編碼位元遮罩（`0x0256` `GET_HQ_CODEC_CONFIG`）

逆向來源：`LW5/e.G(I)` 對 `0x0256` 回應位元組之位元測試邏輯：

| Bit | 遮罩值 | 對應支援編碼 | 說明 |
|:---:|:---:|---|---|
| *(基準)* | — | **SBC** | A2DP 規範強制必備，所有耳機預設皆支援 |
| `bit 1` | `0x02` | **AAC** | 支援 MPEG-2/4 AAC |
| `bit 2` | `0x04` | **LDAC** | 支援 LDAC（990 kbps） |
| `bit 3` | `0x08` | **aptX Adaptive / Lossless** | 支援高通 aptX Adaptive / Lossless |

- **常見遮罩範例：**
  - `0x02` → `SBC, AAC`
  - `0x06` (`0x02 | 0x04`) → `SBC, AAC, LDAC`
  - `0x0A` (`0x02 | 0x08`) → `SBC, AAC, aptX Adaptive / Lossless`
  - `0x0E` (`0x02 | 0x04 | 0x08`) → `SBC, AAC, LDAC, aptX Adaptive / Lossless`（旗艦全支援，本專案模擬器預設值）

### 5.3 Windows A2DP 音訊端點與格式解析規格

為免除管理員權限依賴（`HKLM\SYSTEM\CurrentControlSet\Services\BthA2dp\SharedState` 於一般使用者權限下會回傳 `WinError 5`），Windows 版直接以唯讀方式讀取無須提權的登錄檔路徑：

| 項目 | Windows Registry 路徑 / Key | 解析方式 |
|---|---|---|
| 音訊渲染端點列舉 | `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render\<GUID>` | 檢查 `DeviceState`（`1` = `DEVICE_STATE_ACTIVE` 優先於 `4` = `NOTPRESENT`） |
| A2DP 立體聲比對與 MAC 提取 | `Properties\{b3f8fa53-0004-438e-9003-51a46e139bfc},2` | 篩選包含 A2DP Sink UUID `0000110B` 之 `BTHENUM` 字串，並以正規式 `&([0-9A-Fa-f]{12})_` 萃取 12 碼藍牙 MAC |
| 裝置顯示名稱 | `Properties\{b3f8fa53-0004-438e-9003-51a46e139bfc},6` | 裝置名稱字串（例如 `vivo TWS 4`） |
| 驅動程式識別 | `Properties\{83da6326-97a6-4088-9453-a1923f573b29},3` | 區分 `microsoft_bluetooth_a2dp_src.inf`（微軟內建驅動）或 `Alternative A2DP Driver`（Luculent Systems，可啟用 LDAC / aptX） |
| 音訊格式（取樣率 / 位元深度 / PCM 位元率） | `Properties\{f19f064d-082c-4e27-bc73-6882a1bb8e4c},0`（`PKEY_AudioEngine_DeviceFormat`）<br>備援：`{e4870e26-3cc5-4cd2-ba46-ca0a9a70ed04},0`（`OEMFormat`） | 跳過 8-byte `PROPVARIANT` 標頭，於 offset `8` 以 Little-Endian `<HHIIHH` 解析 `WAVEFORMATEXTENSIBLE`：`wFormatTag`, `nChannels`, `nSamplesPerSec`, `nAvgBytesPerSec`, `nBlockAlign`, `wBitsPerSample`（若 `wFormatTag == 0xFFFE` 則讀取 offset `26` 之 `wValidBitsPerSample`）；PCM 位元率 = `nAvgBytesPerSec * 8 / 1000` kbps |
| Windows AAC 啟用狀態 | `HKLM\SYSTEM\CurrentControlSet\Services\BthA2dp\Parameters\BluetoothAacEnable` | 數值為 `0` 時強制走 SBC；缺省或非 `0` 時 Windows 10 2004+ / Win 11 預設啟用 AAC |
| 第三方驅動編碼偵測 | `HKLM\SOFTWARE\LuculentSystems\AlternativeA2DPDriver\<MAC*>\Codec` | 若安裝 Alternative A2DP Driver，讀取該耳機指定之 LDAC / aptX 編碼 |

### 5.4 雙來源合併優先順序
1. **已建立 RFCOMM GAIA 連線且耳機回報 `0x0258`（`codec_code >= 0`）**：編碼與藍牙位元率以耳機即時回報為準（來源標示「耳機即時回報 (GAIA 0x0258)」），並同時附上 Windows 端點的取樣率 / 位元深度 / PCM 位元率。
2. **尚未建立 RFCOMM 或耳機未回報 `0x0258`**：改由 Windows A2DP 端點與驅動組態推斷編碼（來源標示「Microsoft Bluetooth A2DP 偵測」或「Alternative A2DP Driver 偵測」），並顯示實際取樣率、位元深度與 PCM 位元率。

---

## 6. BLE Fast Pair 廣播封包格式

來源類別：`TwsParserV1`, `Lw0/a`。開盒時耳機發送含 `0x8486` 或 `0x0837`（`2103`）之 Service Data (`0x16`) / Manufacturer Data (`0xFF`) 廣播，相對於 AD 長度位元組偏移（WinRT `DataSection` 不含前 2 bytes，因此偏移量減 2）：

| 原始偏移 | WinRT DataSection 偏移 | 欄位 | 說明 |
|:---:|:---:|---|---|
| `+2..+3` | `0..1` | UUID16 (LE) | `0x8486` 或 `0x0837` |
| `+12` | `10` | Flags | `(b >> 3) & 0x03` = 配對狀態；`b & 0x07` = 盒內耳機狀態/數量 |
| `+13` | `11` | Box Battery | i8 (`0..100`, `-1`=未知) |
| `+14` | `12` | Right Battery | i8 |
| `+15` | `13` | Left Battery | i8 |
| `+16` | `14` | Charge State | `bit0`=左、`bit1`=右、`bit2`=盒 |
| `+17` | `15` | Model ID | u8，對應第 7 節 51 款型號表 |
| `+18..+21` | `16..19` | Mask Data | 4 bytes |

---

## 7. 51 款 vivo / iQOO TWS 完整型號設定檔對照表（`assets/tws_config.json`）

`assets/tws_config.json` 提取自官方 APK，共收錄 **51 筆子型號設定檔**（涵蓋 **26 個機型系列**）。同一機型通常以連續 Model ID 區分不同配色（例如 `vivo TWS 4` 之 `120`/`121`、`iQOO TWS 1` 之 `96`/`97`/`98`），並對應各自的 `assets/<file_model>/ic_left.png`、`ic_right.png` 與 `assets/setting_connect/device_<file_model>.png` 圖示資源。

### 7.1 設定檔欄位與 `feature` 功能等級規格說明

| 欄位 / Feature Key | 可能值 | 規格說明 |
|---|---|---|
| `model` | `0..145` (`0x00..0x91`) | 唯一耳機子型號代碼，與 GAIA `0x0209` byte 6 及 BLE Fast Pair offset `+17` 一致 |
| `project_name` | 如 `DPD2327A` | vivo 內部硬體專案代號（早期一代/二代型號留空） |
| `device_type` | `1` / `11` / `12` | 裝置世代與外觀型態分類：`1`=初代至 2023 年前期款（28 筆）、`11`=2023 下半年起入耳/新平台款（18 筆）、`12`=半入耳新平台 Air2/A2 系列（5 筆） |
| `bitmap_data.file_model` | 整數 | 對應 `assets/<file_model>/` 左右耳圖示資料夾（部分型號共用同外觀模具圖示，如 `28`→`32`、`64`→`60`） |
| `noise_reduction` | `0`..`5` | 降噪能力等級：<br>- `0`：無主動降噪<br>- `1`：初代 ANC（TWS 2：深度/常規/輕度/智慧 + 通透）<br>- `2`：進階 ANC + 抗風噪 + 進階通透效果（TWS 3 / X1 / iQOO TWS 1）<br>- `3`：旗艦 ANC + 抗風噪 + 進階通透 + 體溫偵測（TWS 3 Pro）<br>- `4`：輕量/半入耳 ANC + 抗風噪（搭配 `noise_no_trans=1` 表示無通透模式，如 Air Pro / A1 Pro；`noise_no_trans=0` 表示含通透，如 TWS 3e / iQOO TWS 1e）<br>- `5`：最新一代多場景 ANC（深度/均衡/輕度/智慧/飛機/地鐵/辦公 + 通透三檔，如 TWS 4 / TWS 4 Hi-Fi / iQOO TWS 2） |
| `noise_anti_wind` | `1` | 支援抗風噪開關（`0x015E` / `0x025E`） |
| `noise_no_trans` | `0` / `1` | `1` = 降噪機型但不含通透模式（半入耳 Air Pro / A1 Pro 系列） |
| `audio_effect` | `0`..`6` | DeepX 音效版本與品牌預設組別：`0`=無、`1`=vivo DeepX 早期版、`2`=iQOO Monster Sound 早期版、`3`=vivo A/X 系列音效、`4`=vivo DeepX 3.0 新版、`5`=iQOO DeepX 3.0 / Monster Sound 新版、`6`=vivo A2/A3 系列音效 |
| `ear_custom_effect` | `0` / `1` | 支援耳道適配定製音效（搭配 `libnative-vafx.so` 計算） |
| `touch_operation` | `1`..`4` | 觸控手勢世代：`1`=基礎雙擊/滑動、`2`=標準觸控（無壓感）、`3`=壓感/長按 + 雙擊 + 滑動音量、`4`=最新壓感/三擊/快捷按鍵全功能（TWS 4 / iQOO TWS 2 系列） |
| `earphone_monitor` | `0` / `1` | 支援入耳配戴檢測（`0x0103` / `0x0203`） |
| `earphone_fit_test` | `0` / `1` | 支援耳塞貼合度檢測（`0x0132` / `0x0232`） |
| `low_latency_gaming` | `1` | 支援獨立電競低延遲開關（`0x0151` / `0x0251`） |
| `hearing_protection` | `1` / `2` | 聽力保護功能版本（`0x0152` / `0x0252`） |
| `temperature` | `1` | 支援耳內體溫偵測（`vivo TWS 3 Pro` 專屬） |
| `version_upgrade` | `1` / `3` | OTA 韌體升級協議版本（v1 舊版 / v3 新版） |
| `fast_learning` | `1`..`4` | 新手快速操作指引版本 |
| `privacy` | `0` / `1` | 隱私聲明頁面開關 |

> **靜態設定 vs. 動態能力說明：** 雙裝置連線（`dual_connection`）、空間音訊（`spatial_audio`）與實際支援的高音質編碼清單（SBC / AAC / LDAC / aptX Adaptive / aptX Lossless），並非寫死於 `tws_config.json`，而是在 RFCOMM 連線後由耳機韌體透過 **`0x021D` (`GET_SUPPORT_FEATURES_V2`)** 與 **`0x0256` (`GET_HQ_CODEC_CONFIG`)** 動態回報。

### 7.2 全部 51 款 vivo / iQOO TWS 型號完整規格清單

| # | Model ID | Hex | 型號名稱 | 專案代號 | 裝置類型 | 圖示目錄 | 降噪等級 (`noise_reduction`) | 音效等級 (`audio_effect`) | 觸控等級 (`touch_operation`) | 配戴 / 貼合 | 其他功能旗標 |
|---:|---:|:---:|---|---|:---:|:---:|---|---|---|:---:|---|
| 1 | `0` | `0x00` | vivo TWS 1 | `—` | `1` | `0` | 0 | 0 | 1 | ✓ / — | OTA v1 |
| 2 | `1` | `0x01` | vivo TWS 1 | `—` | `1` | `1` | 0 | 0 | 1 | ✓ / — | OTA v1 |
| 3 | `16` | `0x10` | vivo TWS Neo | `—` | `1` | `16` | 0 | 1 | 1 | ✓ / — | OTA v1 |
| 4 | `17` | `0x11` | vivo TWS Neo | `—` | `1` | `16` | 0 | 1 | 1 | ✓ / — | OTA v1 |
| 5 | `28` | `0x1C` | vivo TWS 2 | `—` | `1` | `32` | 1 | 1 | 3 | ✓ / ✓ | OTA v1 |
| 6 | `29` | `0x1D` | vivo TWS 2 | `—` | `1` | `28` | 1 | 1 | 3 | ✓ / ✓ | OTA v1 |
| 7 | `32` | `0x20` | vivo TWS 2e | `—` | `1` | `32` | 0 | 1 | 2 | — / ✓ | OTA v1 |
| 8 | `33` | `0x21` | vivo TWS 2e | `—` | `1` | `28` | 0 | 1 | 2 | — / ✓ | OTA v1 |
| 9 | `48` | `0x30` | vivo TWS Air | `DPD2135A` | `1` | `48` | 0 | 1 | 2 | — / ✓ | OTA v1 |
| 10 | `49` | `0x31` | vivo TWS Air | `DPD2135A` | `1` | `49` | 0 | 1 | 2 | — / ✓ | OTA v1 |
| 11 | `60` | `0x3C` | vivo TWS 3 | `DPD2205A` | `1` | `60` | 2 + 抗風噪 | 1 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 12 | `61` | `0x3D` | vivo TWS 3 | `DPD2205A` | `1` | `61` | 2 + 抗風噪 | 1 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 13 | `64` | `0x40` | vivo TWS 3 Pro | `DPD2206A` | `1` | `60` | 3 + 抗風噪 | 1 + 耳道定製 | 3 | ✓ / ✓ | 體溫偵測、快速指引 v1、OTA v3、隱私聲明 |
| 14 | `65` | `0x41` | vivo TWS 3 Pro | `DPD2206A` | `1` | `65` | 3 + 抗風噪 | 1 + 耳道定製 | 3 | ✓ / ✓ | 體溫偵測、快速指引 v1、OTA v3、隱私聲明 |
| 15 | `68` | `0x44` | iQOO TWS Air | `DPD2135A` | `1` | `68` | 0 | 2 | 2 | — / ✓ | OTA v3 |
| 16 | `69` | `0x45` | iQOO TWS Air | `DPD2135A` | `1` | `69` | 0 | 2 | 2 | — / ✓ | OTA v3 |
| 17 | `72` | `0x48` | vivo TWS Air Pro | `DPD2220` | `1` | `72` | 4 + 抗風噪 (無通透) | 1 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 18 | `73` | `0x49` | vivo TWS Air Pro | `DPD2220` | `1` | `73` | 4 + 抗風噪 (無通透) | 1 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 19 | `76` | `0x4C` | vivo TWS A1 Pro | `DPD2220` | `1` | `76` | 4 + 抗風噪 (無通透) | 3 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 20 | `77` | `0x4D` | vivo TWS A1 Pro | `DPD2220` | `1` | `77` | 4 + 抗風噪 (無通透) | 3 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 21 | `80` | `0x50` | vivo TWS A1 | `DPD2135A` | `1` | `80` | 0 | 3 | 2 | — / ✓ | OTA v1 |
| 22 | `81` | `0x51` | vivo TWS A1 | `DPD2135A` | `1` | `81` | 0 | 3 | 2 | — / ✓ | OTA v1 |
| 23 | `84` | `0x54` | iQOO TWS Air Pro | `DPD2220` | `1` | `84` | 4 + 抗風噪 (無通透) | 2 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 24 | `85` | `0x55` | iQOO TWS Air Pro | `DPD2220` | `1` | `85` | 4 + 抗風噪 (無通透) | 2 | 2 | ✓ / — | OTA v3、隱私聲明 |
| 25 | `88` | `0x58` | vivo TWS X1 | `DPD2205B` | `1` | `88` | 2 + 抗風噪 | 3 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 26 | `89` | `0x59` | vivo TWS X1 | `DPD2205B` | `1` | `89` | 2 + 抗風噪 | 3 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 27 | `96` | `0x60` | iQOO TWS 1 | `DPD2205C` | `1` | `96` | 2 + 抗風噪 | 2 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 28 | `97` | `0x61` | iQOO TWS 1 | `DPD2205C` | `1` | `97` | 2 + 抗風噪 | 2 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 29 | `98` | `0x62` | iQOO TWS 1 | `DPD2205C` | `11` | `98` | 2 + 抗風噪 | 2 + 耳道定製 | 3 | ✓ / ✓ | 快速指引 v1、OTA v3、隱私聲明 |
| 30 | `100` | `0x64` | vivo TWS Air2 | `DPD2313AB` | `12` | `100` | 0 | 4 | 2 | — / — | 快速指引 v2、OTA v3、隱私聲明 |
| 31 | `101` | `0x65` | vivo TWS Air2 | `DPD2313AB` | `12` | `101` | 0 | 4 | 2 | — / — | 快速指引 v2、OTA v3、隱私聲明 |
| 32 | `104` | `0x68` | vivo TWS A2 | `DPD2313AC` | `12` | `104` | 0 | 6 | 2 | — / — | 快速指引 v2、OTA v3、隱私聲明 |
| 33 | `108` | `0x6C` | iQOO TWS Air2 | `DPD2313B` | `12` | `108` | 0 | 5 | 2 | — / — | 快速指引 v2、OTA v3、隱私聲明 |
| 34 | `109` | `0x6D` | iQOO TWS Air2 | `DPD2313B` | `12` | `109` | 0 | 5 | 2 | — / — | 快速指引 v2、OTA v3、隱私聲明 |
| 35 | `112` | `0x70` | vivo TWS 3e | `DPD2321A` | `11` | `112` | 4 + 抗風噪 | 4 | 2 | ✓ / — | 快速指引 v3、OTA v3、隱私聲明 |
| 36 | `113` | `0x71` | vivo TWS 3e | `DPD2321A` | `11` | `113` | 4 + 抗風噪 | 4 | 2 | ✓ / — | 快速指引 v3、OTA v3、隱私聲明 |
| 37 | `116` | `0x74` | iQOO TWS 1e | `DPD2321B` | `11` | `116` | 4 + 抗風噪 | 5 | 2 | ✓ / — | 快速指引 v3、OTA v3、隱私聲明 |
| 38 | `117` | `0x75` | iQOO TWS 1e | `DPD2321B` | `11` | `117` | 4 + 抗風噪 | 5 | 2 | ✓ / — | 快速指引 v3、OTA v3、隱私聲明 |
| 39 | `120` | `0x78` | vivo TWS 4 | `DPD2327A` | `11` | `120` | 5 | 4 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 40 | `121` | `0x79` | vivo TWS 4 | `DPD2327A` | `11` | `121` | 5 | 4 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 41 | `124` | `0x7C` | iQOO TWS 2 | `DPD2327B` | `11` | `124` | 5 | 5 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 42 | `125` | `0x7D` | iQOO TWS 2 | `DPD2327B` | `11` | `125` | 5 | 5 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 43 | `128` | `0x80` | vivo TWS 4 Hi-Fi | `DPD2328A` | `11` | `128` | 5 | 4 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 44 | `129` | `0x81` | vivo TWS 4 Hi-Fi | `DPD2328A` | `11` | `129` | 5 | 4 + 耳道定製 | 4 | ✓ / ✓ | 低延遲電競、聽力保護 v1、快速指引 v4、OTA v3、隱私聲明 |
| 45 | `132` | `0x84` | vivo TWS 3i | `DPD2407A` | `11` | `132` | 0 | 4 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 46 | `133` | `0x85` | vivo TWS 3i | `DPD2407A` | `11` | `133` | 0 | 4 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 47 | `136` | `0x88` | iQOO TWS 1i | `DPD2407B` | `11` | `136` | 0 | 5 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 48 | `137` | `0x89` | iQOO TWS 1i | `DPD2407B` | `11` | `137` | 0 | 5 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 49 | `140` | `0x8C` | vivo TWS A3 | `DPD2407AB` | `11` | `140` | 0 | 6 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 50 | `144` | `0x90` | vivo TWS 3i 长续航 | `DPD2407AC` | `11` | `144` | 0 | 4 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
| 51 | `145` | `0x91` | vivo TWS 3i 长续航 | `DPD2407AC` | `11` | `145` | 0 | 4 | 2 | — / — | 聽力保護 v2、快速指引 v2、OTA v3、隱私聲明 |
