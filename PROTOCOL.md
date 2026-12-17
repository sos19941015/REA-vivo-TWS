# vivo / iQOO TWS 藍牙協議逆向工程規格書 (PROTOCOL.md)

本文件依據對 `base.apk`（`com.vivo.vivotws`，`versionName = 5.0.2.2.20.0`，SHA-256：`868591800a3191508c3289a8f00cbe04120f5462283ed339548e54d855fc1638`）之靜態逆向工程整理而成。

- **REA Evidence IDs：**
  - Artifact Root：`ev_c800303144cc99750f7f2dda032883a7d6e29718f992d0977c50a20dad60e52b`
  - Artifact Summary：`ev_42bc58bc5850d9ef479788d961caf1a45f99a2fd6368574406dedb0a8a77c51d`
  - Artifact Inventory：`ev_a6a848c9bc7e7d1b87d941bbb883a879fb1bdeba99e3f129ab2388ed6d776b80`

> **分析性質與驗證聲明**
> - 本文所有傳輸層 UUID、GAIA 封包結構、Vendor ID、指令碼（Opcode）、位元遮罩與 BLE 廣播格式皆為直接由 APK Dalvik 位元組碼（`classes.dex`、`classes2.dex`、`classes3.dex`）、`resources.arsc` 與 `assets/tws_config.json` 靜態分析觀測之結果。
> - 由於本機環境未連接實體 vivo/iQOO 耳機，**尚未對實體硬體進行 live RFCOMM/BLE 封包實測**；Windows 版程式內建「協議日誌 / 自訂封包控制台」方便於實機連線時即時檢視 TX/RX 封包與 ACK 狀態。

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
Android 使用 `BluetoothDevice.createInsecureRfcommSocketToServiceRecord(uuid)`（失敗時透過反射 `createRfcommSocket(1)`），UUID 優先順序如下：

1. `GAIA_MAIN_NEO`：`00000837-D102-11E1-9B23-00025B00A5A5`（位元組反轉相容：`a5a5005b-0200-239b-e111-02d137080000`）
2. `GAIA_TRANSPORT_DEFAULT` (SPP)：`00001101-0000-1000-8000-00805F9B34FB`
3. `GAIA_TRANSPORT_LEGACY` (GAIA)：`00001107-D102-11E1-9B23-00025B00A5A5`

### 2.2 裝置辨識 SDP UUID（`LT5/i`, `Lc3/D`）
符合下列任一 SDP UUID 即辨識為 vivo/iQOO 耳機：
- `8486eb03-d102-11e1-9b23-00025b00a5a5`
- `8486eb04-d102-11e1-9b23-00025b00a5a5`
- `8486ffff-d102-11e1-9b23-00025b00a5a5`（運動耳機）
- `00000837-d102-11e1-9b23-00025b00a5a5`
- 或任一以 `8486` 開頭之 UUID（含反轉位元組序）。

### 2.3 BLE GATT（`Lo4/h`, `Lo4/m`）
`GattManager` 僅用於 vivo 帳號 Fast Pair 快速配對與 `createBond`（封包格式 `0xFF 0x55 len cmd payload`），**非**耳機日常設定與控制通道。

---

## 3. GAIA V1/V2 封包格式（`LX1/e`, `LX1/c`, `LX1/f`, `LY1/b`, `La2/b`）

所有多位元組整數皆為 **Big-Endian**；預設 `version = 0x01`、`useChecksum = false`。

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

### ACK 狀態碼（`La2/a`，位於 ACK `payload[0]`）
`0x00` SUCCESS、`0x01` COMMAND_NOT_SUPPORTED、`0x02` NOT_AUTHENTICATED、`0x03` INSUFFICIENT_RESOURCES、`0x04` AUTHENTICATING、`0x05` INVALID_PARAMETER、`0x06` INCORRECT_STATE、`0x07` IN_PROGRESS。

### 初始握手流程（`LV1/c`, `Ld2/b`, `LP3/e.f`）
1. RFCOMM 連線建立後，先傳送 Qualcomm `GET_API_VERSION`：
   - TX：`FF 01 00 00 00 0A 03 00`
   - RX ACK：`vendor=0x000A, cmd=0x8300, payload=[0x00, protoVer, apiMajor, apiMinor]`
2. 握手完成後，依序查詢狀態：`0x0207` → `0x0209` → `0x020D` → `0x020F` → `0x021B` → `0x021C`/`0x021D` → `0x0234` → `0x0215`。
3. 接著依序查詢設定：`0x0230`, `0x0218`, `0x0239`, `0x0203`, `0x020B`, `0x0251`, `0x025E`, `0x0252`, `0x0257`, `0x0202`, `0x0206`, `0x0250`, `0x0231([0x05])`, `0x0231([0x06])`, `0x024C`, `0x0249`。

---

## 4. vivo Vendor (`0x001B`) 指令對照表

慣例：`0x01xx` = SET、`0x02xx` = GET（`SET + 0x0100`）。ACK 回應的 `data` 欄位係指 `payload[1..]`（緊接在 `status = 0x00` 之後）。

### 4.1 狀態與裝置資訊（`LP3/c`）
| Opcode | 名稱 | TX Payload | RX ACK Data (`payload[1..]`) |
|---|---|---|---|
| `0x0207` | Get Battery | 空 | `[left(i8), right(i8), box(i8), chargeState(u8)]`；`-1(0xFF)` 表示未連線/未知。`chargeState`: bit0=左充電, bit1=右充電, bit2=盒充電（`LH5/d$a$a`） |
| `0x0209` | Get Version & Model | 空 | `[lSw(u16be), lHw(u8), rSw(u16be), rHw(u8), model(u8), boxSw(u8), boxHw(u8), primary?(u8)]`；`model` 對應 `tws_config.json` |
| `0x020D` | Get Ear State | 空 | `[earState(u8)]`；bit0=左在盒內, bit1=右在盒內, bit2=左配戴中, bit3=右配戴中（`LT5/b`） |
| `0x020F` | Get Peer MAC | 空 | `[mac[6]]` |
| `0x0215` | Get Serial Number | 空 | `[sn[18], hwFlags?(u8)]` |
| `0x021B` | Get Project & Platform | 空 | `[projLen, project(utf8), platLen, platform(utf8)]` |
| `0x021C` | Get Features V1 | 空 | `[flags...]` |
| `0x021D` | Get Features V2 | 空 | 重複 `(featureId, version)`：2=降噪, 3=音效, 5=觸控, 9=尋找耳機, 12=空間音訊, 17=雙裝置, 18=聽力保護, 20=抗風噪/快捷鍵, 21=超清音質 |
| `0x0234` | Call Noise Reduction Support | 空 | `[supported(0/1)]` |

### 4.2 降噪、音效與智慧設定（`Lr3/c`, `EarbudSettingsFetcher`, `VivoNoiseReductionPreference`）
| SET / GET | 名稱 | Payload 與數值定義 |
|---|---|---|
| `0x0130` / `0x0230` | Noise Control | `[mode, depth]` 或 `[mode, depth, transEffect]`<br>- `mode`: `0`=降噪(ANC), `1`=關閉(Off), `2`=通透(Transparency)（`mode=3, depth=0` 表示需配戴雙耳錯誤）<br>- `depth`: `0`=標準, `1`=輕度, `2`=深度/通用, `3`=智慧動態, `4`=均衡, `5`=飛機, `6`=地鐵, `7`=辦公<br>- `transEffect`: `1`=標準通透, `2`=人聲增強, `3`=高通透 |
| `0x010C` / `0x020C` | Legacy ANC Mode | `[val(u8)]`（早期型號） |
| `0x015E` / `0x025E` | Wind Noise Reduction | `[0/1]` |
| `0x0118` / `0x0218` | DeepX Audio Effect | `0`=標準, `1`=清澈人聲, `2`=超重低音, `3`=清亮高音, `4`=Monster Sound, `5`=沉浸聽書 |
| `0x0139` / `0x0239` | Spatial Audio | `[switch]` 或 `[switch, mode]`（`0`=關, `1`=固定, `2`=頭部追蹤） |
| `0x0151` / `0x0251` | Low-Latency Gaming | `[0/1]` |
| `0x0157` / `0x0257` | HQ Codec | `0`=關閉, `1`=aptX Adaptive, `2`=aptX Lossless, `3`=LDAC, `4`=AAC |
| `0x0103` / `0x0203` | Wear Monitor | `[0/1]`（入耳配戴檢測） |
| `0x010B` / `0x020B` | Auto Play | `[0/1]` |
| `0x0152` / `0x0252` | Hearing Protection | `[0/1]` |
| `0x0132` / `0x0232` | Fit Test | SET `[start(0/1), reason]`; GET `[status(0=無/2=完成/3=測試中), leftFit(0=良), rightFit(0=良)]` |
| `0x0133` | Rename Earbuds | UTF-8 裝置名稱位元組 |
| `0x0120` / `0x0217` | Find Earbuds Ring | 新機型（`find_earphone >= 2`）使用 `0x0120` `[1/0]`；舊機型（`find_earphone == 1`，如 TWS Neo）使用 `0x0217` `[1/0]`（`LK0/h.A1`） |
| `0x0509` | Sync DateTime | `[year//100, year%100, month, day, hour, minute, second]` |

### 4.3 觸控與手勢（`Lr3/c`, `resources.arsc`, `LM5/b`）
| SET / GET | 名稱 | Payload 與數值定義 |
|---|---|---|
| `0x0102` / `0x0202` | Double Click | SET `[val]`（左耳：`0..6`，右耳：`action \| 0x10`）；GET `[left, right]`<br>動作：`0`=語音助手, `1`=播放/暫停, `2`=上一首, `3`=下一首, `5`=即時翻譯, `6`=無 |
| `0x0131` / `0x0231` | Long / Triple Press | GET `[0x05]`（長按）或 `[0x06]`（三擊）；SET `[type, left, right]`<br>長按：`8`=降噪/關, `9`=通透/關, `10`=降噪/通透, `11`=降噪/關/通透, `255`=無<br>三擊：`3`=語音助手, `5`=翻譯, `6`=上一首, `7`=下一首, `255`=無 |
| `0x0106` / `0x0206` | Volume Slide | `0`=關, `1`=左耳, `2`=右耳, `3`=雙耳 |
| `0x0150` / `0x0250` | Quick Touch Button | `[btnType, bitmask]`；bit2 (`0x04`)=播放暫停, bit1 (`0x02`)=接聽掛斷, bit0 (`0x01`)=拒接來電 |

### 4.4 雙裝置連線 Multipoint（`LH3/a`）
| Opcode | 名稱 | Payload 格式 |
|---|---|---|
| `0x024C` | Get Dual Enable | GET 空 → ACK `[enable(0/1)]` |
| `0x014C` | Set Dual Enable | `[hostMac[6], enable(0/1)]` → ACK `payload[7]` 為新狀態 |
| `0x0249` | Get All Devices | 空 → ACK `[count, repeat(mac[6], cod[3], connected(1), nameLen(1), name[nameLen])]` |
| `0x014A` | Set Devices State | `N * 7` bytes：重複 `[mac[6], connectFlag(0/1)]`（本機 Host 固定置於首位且 `flag=1`） |
| `0x024B` | Connect Result Report | `[mac[6], connected(0/1)]` |

---

## 5. BLE Fast Pair 廣播封包格式（`TwsParserV1`, `Lw0/a`）

開盒時耳機發送含 `0x8486` 或 `0x0837`（`2103`）之 Service Data (`0x16`) / Manufacturer Data (`0xFF`) 廣播，相對於 AD 長度位元組偏移（WinRT `DataSection` 不含前 2 bytes，因此偏移量減 2）：

| 原始偏移 | WinRT DataSection 偏移 | 欄位 | 說明 |
|---|---|---|---|
| `+2..+3` | `0..1` | UUID16 (LE) | `0x8486` 或 `0x0837` |
| `+12` | `10` | Flags | `(b >> 3) & 0x03` = 配對狀態；`b & 0x07` = 盒內耳機狀態/數量 |
| `+13` | `11` | Box Battery | i8 (`0..100`, `-1`=未知) |
| `+14` | `12` | Right Battery | i8 |
| `+15` | `13` | Left Battery | i8 |
| `+16` | `14` | Charge State | bit0=左, bit1=右, bit2=盒 |
| `+17` | `15` | Model ID | u8，對應 `assets/tws_config.json` 51 款型號 |
| `+18..+21` | `16..19` | Mask Data | 4 bytes |
