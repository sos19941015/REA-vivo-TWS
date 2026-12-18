package com.vivotws.companion

import android.app.Application
import android.graphics.BitmapFactory
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.vivotws.companion.bluetooth.AndroidAudioInspector
import com.vivotws.companion.bluetooth.AndroidBleScanner
import com.vivotws.companion.bluetooth.AndroidBluetoothScanner
import com.vivotws.companion.bluetooth.AndroidRfcommTransport
import com.vivotws.companion.bluetooth.PairedBtDevice
import com.vivotws.protocol.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.Calendar

data class EarbudImages(
    val left: ImageBitmap? = null,
    val right: ImageBitmap? = null,
)

class TwsViewModel(private val app: Application) : AndroidViewModel(app) {

    val modelDb: TwsModelDatabase = runCatching {
        val raw = app.assets.open("tws_config.json").bufferedReader().use { it.readText() }
        TwsModelDatabase.fromJson(raw)
    }.getOrElse { TwsModelDatabase() }

    val client = VivoTwsClient(viewModelScope, modelDb)
    val earbudState: StateFlow<EarbudState> = client.state

    private val btScanner = AndroidBluetoothScanner(app)
    private val audioInspector = AndroidAudioInspector(app)
    private val bleScanner = AndroidBleScanner(app)

    private val _pairedDevices = MutableStateFlow<List<PairedBtDevice>>(emptyList())
    val pairedDevices: StateFlow<List<PairedBtDevice>> = _pairedDevices.asStateFlow()

    private val _connectingAddress = MutableStateFlow<String?>(null)
    val connectingAddress: StateFlow<String?> = _connectingAddress.asStateFlow()

    private val _bleBroadcasts = MutableStateFlow<Map<String, BleFastPairBroadcast>>(emptyMap())
    val bleBroadcasts: StateFlow<Map<String, BleFastPairBroadcast>> = _bleBroadcasts.asStateFlow()

    private val _bleScanning = MutableStateFlow(false)
    val bleScanning: StateFlow<Boolean> = _bleScanning.asStateFlow()

    private val _statusMessage = MutableStateFlow<String?>(null)
    val statusMessage: StateFlow<String?> = _statusMessage.asStateFlow()

    private val imageCache = mutableMapOf<Int, EarbudImages>()
    private var didAttemptAutoConnect = false

    fun clearStatusMessage() {
        _statusMessage.value = null
    }

    fun loadEarbudImages(modelConfig: TwsModelEntry?): EarbudImages {
        val cfg = modelConfig ?: return EarbudImages()
        imageCache[cfg.model]?.let { return it }

        val folders = listOf(cfg.fileModel.toString(), cfg.model.toString())
        var leftBmp: ImageBitmap? = null
        var rightBmp: ImageBitmap? = null
        for (f in folders) {
            if (leftBmp == null) {
                leftBmp = runCatching {
                    app.assets.open("$f/ic_left.png").use { BitmapFactory.decodeStream(it)?.asImageBitmap() }
                }.getOrNull()
            }
            if (rightBmp == null) {
                rightBmp = runCatching {
                    app.assets.open("$f/ic_right.png").use { BitmapFactory.decodeStream(it)?.asImageBitmap() }
                }.getOrNull()
            }
            if (leftBmp != null && rightBmp != null) break
        }
        return EarbudImages(leftBmp, rightBmp).also { imageCache[cfg.model] = it }
    }

    fun scanPairedAndAudio(autoConnectIfFound: Boolean = false) {
        val list = btScanner.getPairedDevices { name -> modelDb.matchByName(name)?.name }
        _pairedDevices.value = list
        audioInspector.queryActiveAudio(earbudState.value.deviceAddress.ifEmpty { null }) { info ->
            client.updateOsAudio(info)
        }

        if (autoConnectIfFound && !didAttemptAutoConnect && !earbudState.value.connected && _connectingAddress.value == null) {
            val activeVivo = list.firstOrNull { it.isVivoTws && it.isSystemConnected }
            if (activeVivo != null) {
                didAttemptAutoConnect = true
                connectDevice(activeVivo.address)
            }
        }
    }

    fun connectPrimaryVivoOrPrompt() {
        val list = _pairedDevices.value
        val target = list.firstOrNull { it.isVivoTws && it.isSystemConnected }
            ?: list.firstOrNull { it.isVivoTws }
        if (target != null) {
            connectDevice(target.address)
        } else {
            _statusMessage.value = "找不到已配對的 vivo / iQOO 耳機，請先在系統藍牙配對"
        }
    }

    fun toggleBleScan() {
        if (_bleScanning.value) {
            bleScanner.stop()
            _bleScanning.value = false
        } else {
            _bleBroadcasts.value = emptyMap()
            bleScanner.start(
                modelResolver = { id -> modelDb.getById(id)?.name ?: "vivo 耳機" },
                onBroadcast = { b -> _bleBroadcasts.update { it + (b.address to b) } },
            )
            _bleScanning.value = true
        }
    }

    fun connectDevice(address: String) {
        if (_connectingAddress.value != null) return
        viewModelScope.launch {
            val dev = btScanner.getRemoteDevice(address)
            if (dev == null) {
                _statusMessage.value = "找不到藍牙裝置"
                return@launch
            }
            _connectingAddress.value = address
            runCatching {
                client.connect(AndroidRfcommTransport(btScanner.adapter, dev, viewModelScope))
                audioInspector.queryActiveAudio(address) { client.updateOsAudio(it) }
                _statusMessage.value = "已連線至 ${earbudState.value.deviceName}"
            }.onFailure { e ->
                _statusMessage.value = e.message ?: "耳機連線失敗"
            }
            _connectingAddress.value = null
        }
    }

    fun connectSimulator(modelId: Int = 120) {
        viewModelScope.launch {
            val name = modelDb.getById(modelId)?.name ?: "vivo TWS 4"
            client.connect(MockTwsTransport(modelId = modelId, deviceName = "$name (體驗模式)"))
            _statusMessage.value = "已開啟體驗模式：$name"
        }
    }

    fun disconnect() {
        viewModelScope.launch {
            client.disconnect()
            _statusMessage.value = "已中斷耳機連線"
        }
    }

    private fun runEarbudAction(
        successLabel: String? = null,
        block: suspend () -> GaiaPacket?,
    ) {
        if (!earbudState.value.connected) {
            _statusMessage.value = "請先連線耳機後再調整設定"
            return
        }
        viewModelScope.launch {
            val ack = runCatching { block() }.getOrElse { e ->
                _statusMessage.value = "傳送失敗：${e.message}"
                return@launch
            }
            when (ack?.ackStatus) {
                GaiaAckStatus.SUCCESS -> if (successLabel != null) _statusMessage.value = successLabel
                GaiaAckStatus.COMMAND_NOT_SUPPORTED,
                GaiaAckStatus.INVALID_PARAMETER -> _statusMessage.value = "此耳機韌體不支援該選項"
                GaiaAckStatus.INCORRECT_STATE -> _statusMessage.value = "耳機目前狀態無法執行（請確認雙耳已取出配戴）"
                null -> _statusMessage.value = "耳機無回應，請確認耳機仍在連線範圍內"
                else -> _statusMessage.value = "設定未生效"
            }
        }
    }

    fun setNoiseControl(mode: NoiseMode, depth: AncDepth, trans: TransparentEffect) =
        runEarbudAction { client.setNoiseControl(mode, depth, trans) }

    fun setWindNoise(enabled: Boolean) =
        runEarbudAction { client.setWindNoise(enabled) }

    fun setAudioEffect(effect: AudioEffect) =
        runEarbudAction("已切換至 ${effect.label}") { client.setAudioEffect(effect) }

    fun setSpatialAudio(mode: SpatialAudioMode) =
        runEarbudAction { client.setSpatialAudio(mode) }

    fun setLowLatencyGaming(enabled: Boolean) =
        runEarbudAction(if (enabled) "已開啟遊戲低延遲" else "已關閉遊戲低延遲") {
            client.setLowLatencyGaming(enabled)
        }

    fun setHqCodecPreference(code: Int) =
        runEarbudAction("已更新高音質編碼偏好") { client.setHqCodecPreference(code) }

    fun setWearMonitor(enabled: Boolean) =
        runEarbudAction { client.setWearMonitor(enabled) }

    fun setAutoPlay(enabled: Boolean) =
        runEarbudAction { client.setAutoPlay(enabled) }

    fun setHearingProtection(enabled: Boolean) =
        runEarbudAction { client.setHearingProtection(enabled) }

    fun setRing(ring: Boolean) =
        runEarbudAction(if (ring) "正在讓耳機發出提示音..." else "已停止尋找提示音") {
            client.setFindEarbudsRing(ring)
        }

    fun startFitTest() =
        runEarbudAction("已完成耳塞貼合度檢測") { client.startFitTest() }

    fun renameEarbuds(name: String) {
        val trimmed = name.trim()
        if (trimmed.isEmpty()) {
            _statusMessage.value = "耳機名稱不能為空"
            return
        }
        runEarbudAction("耳機名稱已更新為「$trimmed」") { client.renameEarbuds(trimmed) }
    }

    fun syncDateTimeNow() = runEarbudAction("已同步手機時間至耳機") {
        val cal = Calendar.getInstance()
        client.syncDateTime(
            cal.get(Calendar.YEAR),
            cal.get(Calendar.MONTH) + 1,
            cal.get(Calendar.DAY_OF_MONTH),
            cal.get(Calendar.HOUR_OF_DAY),
            cal.get(Calendar.MINUTE),
            cal.get(Calendar.SECOND),
        )
    }

    fun setDoubleClick(isRight: Boolean, action: DoubleClickAction) =
        runEarbudAction { client.setDoubleClick(isRight, action) }

    fun setLongPress(left: LongPressAction, right: LongPressAction) =
        runEarbudAction { client.setLongPress(left, right) }

    fun setTriplePress(left: TriplePressAction, right: TriplePressAction) =
        runEarbudAction { client.setTriplePress(left, right) }

    fun setVolumeSlide(mode: VolumeSlideMode) =
        runEarbudAction { client.setVolumeSlide(mode) }

    fun setQuickTouchMask(mask: Int) =
        runEarbudAction { client.setQuickTouchMask(mask) }

    fun setDualEnabled(enabled: Boolean) =
        runEarbudAction { client.setDualConnectionEnabled(enabled) }

    fun setDualDeviceConnect(mac: String, connect: Boolean) =
        runEarbudAction { client.setDualDeviceConnection(mac, connect) }

    override fun onCleared() {
        bleScanner.stop()
        super.onCleared()
    }
}
