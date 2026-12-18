# vivo TWS Companion (Kotlin Multiplatform + Android Jetpack Compose)

基於對 `com.vivo.vivotws` v5.0.2.2.20.0 逆向工程完全以 **100% 純 Kotlin** 重構的精簡解鎖版專案。

## 模組架構

- **`:core-protocol`**（Kotlin Multiplatform `commonMain` + `jvm`，零 Android 依賴，未來可直接共用給 Windows/Desktop Compose）：
  - `GaiaProtocol.kt`：Qualcomm GAIA V1/V2 封包編解碼、分片重組、XOR 校驗與雜訊同步
  - `VivoCommands.kt`：vivo Vendor (`0x001B`) 完整指令集與枚舉（**全部 6 種 DeepX 音效含 `Monster Sound` 全機型解鎖**）
  - `AudioCodecInfo.kt`：GAIA `0x0258` / `0x0256` 編碼與位元遮罩 + 系統 A2DP / LE Audio (`LC3`) 彙整
  - `BleFastPairParser.kt`：被動 BLE Fast Pair (`0x8486` / `0x0837`) 電量廣播解析
  - `TwsModelDatabase.kt`：51 款 vivo / iQOO TWS 型號設定檔資料庫（`tws_config.json`）
  - `TwsTransport.kt`：`TwsTransport` 抽象介面與 51 款型號離線模擬器 (`MockTwsTransport`)
  - `VivoTwsClient.kt`：協程化 GAIA 客戶端與 `StateFlow<EarbudState>` 狀態機
- **`:androidApp`**（Kotlin + Jetpack Compose + Material 3）：
  - `AndroidBluetoothTransport.kt`：原生 `BluetoothSocket` RFCOMM（`GAIA_MAIN_NEO` → `SPP` → `GAIA_LEGACY` → 通道 1）
  - `AndroidAudioInspector.kt`：Android `BluetoothA2dp` + Android 13+ `BluetoothLeAudio (LC3)` 即時編碼偵測
  - `AndroidBleScanner.kt`：BLE 開盒廣播電量被動監聽
  - `TwsViewModel.kt` + `MainActivity.kt`：五分頁 Material 3 深色介面（連線 / 控制 / 觸控 / 雙裝置 / 協議日誌）

## 已移除的原廠冗餘元件

- 移除 vivo 帳號登入、雲端加解密、VCode 遙測與隱私彈窗（零 `.so` 原生庫依賴）
- 移除韌體 OTA 線上升級（避免刷機風險）
- 移除 Jovi 語音助手、即時翻譯、體溫偵測、KTV 模式與新手引導動畫

## 建置與測試

以 Android Studio（Ladybug / 2024.2+，內建 JDK 17）開啟 `vivo-tws-kotlin/` 即可直接建置與安裝 APK，或在指令列執行：

```powershell
# 執行純 Kotlin 協議核心單元測試
./gradlew :core-protocol:jvmTest

# 編譯 Android Debug APK
./gradlew :androidApp:assembleDebug
```
