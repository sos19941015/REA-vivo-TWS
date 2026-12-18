package com.vivotws.protocol

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull

data class ProtocolLogEntry(
    val direction: String, // "TX" or "RX"
    val vendorId: Int,
    val commandId: Int,
    val commandName: String,
    val hex: String,
    val ackStatus: String? = null,
)

data class EarbudState(
    val connected: Boolean = false,
    val simulator: Boolean = false,
    val deviceName: String = "",
    val deviceAddress: String = "",
    val localHostMac: String = "00:00:00:00:00:00",
    val apiVersion: String = "",
    val peerMac: String = "",
    val battery: BatteryStatus = BatteryStatus(),
    val earWear: EarWearState = EarWearState(),
    val version: VersionInfo = VersionInfo(),
    val serialNumber: String = "",
    val projectName: String = "",
    val platformName: String = "",
    val modelConfig: TwsModelEntry? = null,
    val noiseMode: NoiseMode = NoiseMode.OFF,
    val ancDepth: AncDepth = AncDepth.DEEP,
    val transparentEffect: TransparentEffect = TransparentEffect.STANDARD,
    val noiseWearBothWarning: Boolean = false,
    val windNoiseReduction: Boolean = false,
    val audioEffect: AudioEffect = AudioEffect.STANDARD,
    val spatialAudioMode: SpatialAudioMode = SpatialAudioMode.OFF,
    val lowLatencyGaming: Boolean = false,
    val wearMonitor: Boolean = false,
    val autoPlay: Boolean = false,
    val hearingProtection: Boolean = false,
    val hqCodecPreference: Int = -1,
    val hqCurrentCodec: Int = -1,
    val hqCodecConfigMask: Int = 0,
    val osAudio: OsAudioEndpointInfo? = null,
    val doubleClickLeft: DoubleClickAction = DoubleClickAction.PLAY_PAUSE,
    val doubleClickRight: DoubleClickAction = DoubleClickAction.NEXT_TRACK,
    val longPressLeft: LongPressAction = LongPressAction.ANC_OFF_TRANS,
    val longPressRight: LongPressAction = LongPressAction.ANC_OFF_TRANS,
    val triplePressLeft: TriplePressAction = TriplePressAction.PREV_TRACK,
    val triplePressRight: TriplePressAction = TriplePressAction.NEXT_TRACK,
    val volumeSlide: VolumeSlideMode = VolumeSlideMode.BOTH,
    val quickTouchType: Int = 1,
    val quickTouchMask: Int = 0,
    val fitTestStatus: Int = 0,
    val fitTestLeft: Int = -1,
    val fitTestRight: Int = -1,
    val dualConnectionEnabled: Boolean = false,
    val dualDevices: List<DualDeviceInfo> = emptyList(),
) {
    val audioCodecSummary: AudioCodecSummary
        get() = buildAudioCodecSummary(
            earbudCurrentCodec = hqCurrentCodec,
            earbudCodecConfigMask = hqCodecConfigMask,
            osAudio = osAudio,
            earbudCodecPreference = hqCodecPreference,
        )
}

class VivoTwsClient(
    private val scope: CoroutineScope,
    private val modelDb: TwsModelDatabase = TwsModelDatabase(),
) {
    private val _state = MutableStateFlow(EarbudState())
    val state: StateFlow<EarbudState> = _state.asStateFlow()

    private val _logs = MutableStateFlow<List<ProtocolLogEntry>>(emptyList())
    val logs: StateFlow<List<ProtocolLogEntry>> = _logs.asStateFlow()

    private var transport: TwsTransport? = null
    private var rxJob: Job? = null
    private val parser = GaiaStreamParser()
    private val sendMutex = Mutex()
    private val pendingMutex = Mutex()
    private val pending = mutableMapOf<Pair<Int, Int>, CompletableDeferred<GaiaPacket>>()

    fun updateOsAudio(osAudio: OsAudioEndpointInfo?) {
        _state.update { it.copy(osAudio = osAudio) }
    }

    fun clearLogs() {
        _logs.value = emptyList()
    }

    suspend fun connect(
        newTransport: TwsTransport,
        localHostMac: String = if (newTransport.isSimulator) "AA:BB:CC:11:22:33" else "00:00:00:00:00:00",
    ) {
        disconnect()
        parser.reset()
        transport = newTransport

        // Subscribe UNDISPATCHED before connect() so zero early RFCOMM/simulator frames are missed
        rxJob = scope.launch(start = CoroutineStart.UNDISPATCHED) {
            newTransport.incomingChunks.collect { chunk ->
                for (pkt in parser.feed(chunk)) {
                    onPacketReceived(pkt)
                }
            }
        }

        newTransport.connect()

        val initialModel = modelDb.matchByName(newTransport.deviceName)
        _state.update {
            EarbudState(
                connected = true,
                simulator = newTransport.isSimulator,
                deviceName = newTransport.deviceName,
                deviceAddress = newTransport.deviceAddress,
                localHostMac = localHostMac,
                modelConfig = initialModel,
                osAudio = it.osAudio,
            )
        }

        // 1. Qualcomm GAIA Handshake: GET_API_VERSION (0x0300)
        val apiAck = sendCommand(GaiaConstants.VENDOR_QUALCOMM, GaiaConstants.CMD_GET_API_VERSION)
        if (apiAck != null && apiAck.ackStatus == GaiaAckStatus.SUCCESS && apiAck.ackData.size >= 3) {
            val d = apiAck.ackData
            val verStr = "proto=${d[0].toInt() and 0xFF} API=${d[1].toInt() and 0xFF}.${d[2].toInt() and 0xFF}"
            _state.update { it.copy(apiVersion = verStr) }
        }
        // 2. Full status & settings sync
        refreshAll()
    }

    suspend fun disconnect() {
        rxJob?.cancel()
        rxJob = null
        transport?.disconnect()
        transport = null
        pendingMutex.withLock {
            pending.values.forEach { it.cancel() }
            pending.clear()
        }
        _state.update { EarbudState(osAudio = it.osAudio) }
    }

    suspend fun refreshAll() {
        val syncCmds = listOf(
            VivoCommand.GET_BATTERY,
            VivoCommand.GET_VERSION,
            VivoCommand.GET_EAR_STATE,
            VivoCommand.GET_PEER_MAC,
            VivoCommand.GET_PLATFORM_PROJECT,
            VivoCommand.GET_SUPPORT_FEATURES_V2,
            VivoCommand.GET_CALL_NOISE_REDUCTION,
            VivoCommand.GET_SERIAL_NUMBER,
            VivoCommand.GET_NOISE_CONTROL,
            VivoCommand.GET_AUDIO_EFFECT,
            VivoCommand.GET_SPATIAL_AUDIO,
            VivoCommand.GET_WEAR_MONITOR,
            VivoCommand.GET_AUTO_PLAY,
            VivoCommand.GET_LOW_LATENCY_GAMING,
            VivoCommand.GET_WIND_NOISE_REDUCTION,
            VivoCommand.GET_HEARING_PROTECTION,
            VivoCommand.GET_HQ_CODEC_CONFIG,
            VivoCommand.GET_HQ_CODEC,
            VivoCommand.GET_HQ_CODEC_CURRENT,
            VivoCommand.GET_DOUBLE_CLICK,
            VivoCommand.GET_VOLUME_SLIDE,
            VivoCommand.GET_QUICK_TOUCH_BUTTON,
            VivoCommand.GET_DUAL_CONNECTION_ENABLE,
            VivoCommand.GET_DUAL_ALL_DEVICES,
        )
        for (cmd in syncCmds) {
            if (transport?.isConnected != true) break
            sendVivo(cmd)
        }
        if (transport?.isConnected == true) {
            sendVivo(VivoCommand.GET_PRESS_GESTURE, byteArrayOf(0x05))
            sendVivo(VivoCommand.GET_PRESS_GESTURE, byteArrayOf(0x06))
        }
    }

    /**
     * Sends 3-byte [mode, depth, transEffect] only if model supports advanced transparency
     * (noise_reduction in {2, 3, 5}) or when switching to TRANSPARENCY; otherwise sends 2-byte [mode, depth].
     */
    suspend fun setNoiseControl(
        mode: NoiseMode,
        depth: AncDepth,
        transEffect: TransparentEffect? = null,
    ): GaiaPacket? {
        val cfg = _state.value.modelConfig
        val includeTrans = transEffect != null && (cfg == null || cfg.supportsTransparentEffect)
        val payload = if (includeTrans) {
            byteArrayOf(mode.code.toByte(), depth.code.toByte(), transEffect!!.code.toByte())
        } else {
            byteArrayOf(mode.code.toByte(), depth.code.toByte())
        }
        val ack = sendVivo(VivoCommand.SET_NOISE_CONTROL, payload)
        if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
            _state.update {
                it.copy(
                    noiseMode = mode,
                    ancDepth = depth,
                    transparentEffect = transEffect ?: it.transparentEffect,
                    noiseWearBothWarning = false,
                )
            }
        }
        return ack
    }

    suspend fun setWindNoise(enabled: Boolean): GaiaPacket? =
        sendVivo(VivoCommand.SET_WIND_NOISE_REDUCTION, byteArrayOf(if (enabled) 1 else 0)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(windNoiseReduction = enabled) }
            }
        }

    /** Sets any DeepX preset (0..5), including Monster Sound (4) unlocked for all models. */
    suspend fun setAudioEffect(effect: AudioEffect): GaiaPacket? =
        sendVivo(VivoCommand.SET_AUDIO_EFFECT, byteArrayOf(effect.code.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(audioEffect = effect) }
            }
        }

    suspend fun setSpatialAudio(mode: SpatialAudioMode): GaiaPacket? =
        sendVivo(VivoCommand.SET_SPATIAL_AUDIO, byteArrayOf(if (mode != SpatialAudioMode.OFF) 1 else 0, mode.code.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(spatialAudioMode = mode) }
            }
        }

    suspend fun setLowLatencyGaming(enabled: Boolean): GaiaPacket? =
        sendVivo(VivoCommand.SET_LOW_LATENCY_GAMING, byteArrayOf(if (enabled) 1 else 0)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(lowLatencyGaming = enabled) }
            }
        }

    suspend fun setHqCodecPreference(codecCode: Int): GaiaPacket? =
        sendVivo(VivoCommand.SET_HQ_CODEC, byteArrayOf(codecCode.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(hqCodecPreference = codecCode) }
            }
            sendVivo(VivoCommand.GET_HQ_CODEC_CURRENT)
        }

    suspend fun setWearMonitor(enabled: Boolean): GaiaPacket? =
        sendVivo(VivoCommand.SET_WEAR_MONITOR, byteArrayOf(if (enabled) 1 else 0)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(wearMonitor = enabled) }
            }
        }

    suspend fun setAutoPlay(enabled: Boolean): GaiaPacket? =
        sendVivo(VivoCommand.SET_AUTO_PLAY, byteArrayOf(if (enabled) 1 else 0)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(autoPlay = enabled) }
            }
        }

    suspend fun setHearingProtection(enabled: Boolean): GaiaPacket? =
        sendVivo(VivoCommand.SET_HEARING_PROTECTION, byteArrayOf(if (enabled) 1 else 0)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(hearingProtection = enabled) }
            }
        }

    suspend fun setFindEarbudsRing(ring: Boolean): GaiaPacket? {
        val cmd = if (_state.value.modelConfig?.findEarphoneV1 == true) {
            VivoCommand.SET_AUDIO_PLAY_LEGACY
        } else {
            VivoCommand.SET_AUDIO_PLAY_STATE
        }
        return sendVivo(cmd, byteArrayOf(if (ring) 1 else 0))
    }

    suspend fun startFitTest(): GaiaPacket? =
        sendVivo(VivoCommand.SET_FIT_TEST, byteArrayOf(1, 0))

    suspend fun renameEarbuds(newName: String): GaiaPacket? =
        sendVivo(VivoCommand.SET_DEVICE_NAME, newName.encodeToByteArray()).also {
            if (it?.ackStatus == GaiaAckStatus.SUCCESS) {
                _state.update { s -> s.copy(deviceName = newName) }
            }
        }

    suspend fun syncDateTime(year: Int, month: Int, day: Int, hour: Int, minute: Int, second: Int): GaiaPacket? =
        sendVivo(VivoCommand.SYNC_DATETIME, VivoPayloadCodecs.encodeDateTime(year, month, day, hour, minute, second))

    suspend fun setDoubleClick(isRight: Boolean, action: DoubleClickAction): GaiaPacket? =
        sendVivo(VivoCommand.SET_DOUBLE_CLICK, VivoPayloadCodecs.encodeDoubleClick(isRight, action)).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update {
                    if (isRight) it.copy(doubleClickRight = action) else it.copy(doubleClickLeft = action)
                }
            }
        }

    suspend fun setLongPress(left: LongPressAction, right: LongPressAction): GaiaPacket? =
        sendVivo(VivoCommand.SET_PRESS_GESTURE, byteArrayOf(0x05, left.code.toByte(), right.code.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(longPressLeft = left, longPressRight = right) }
            }
        }

    suspend fun setTriplePress(left: TriplePressAction, right: TriplePressAction): GaiaPacket? =
        sendVivo(VivoCommand.SET_PRESS_GESTURE, byteArrayOf(0x06, left.code.toByte(), right.code.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(triplePressLeft = left, triplePressRight = right) }
            }
        }

    suspend fun setVolumeSlide(mode: VolumeSlideMode): GaiaPacket? =
        sendVivo(VivoCommand.SET_VOLUME_SLIDE, byteArrayOf(mode.code.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(volumeSlide = mode) }
            }
        }

    suspend fun setQuickTouchMask(mask: Int, btnType: Int = _state.value.quickTouchType): GaiaPacket? =
        sendVivo(VivoCommand.SET_QUICK_TOUCH_BUTTON, byteArrayOf(btnType.toByte(), mask.toByte())).also { ack ->
            if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
                _state.update { it.copy(quickTouchType = btnType, quickTouchMask = mask) }
            }
        }

    /**
     * 0x014C: [hostMac[6], enable(0/1)].
     * Uses localHostMac (never the earbud's own MAC).
     */
    suspend fun setDualConnectionEnabled(enabled: Boolean, hostMacOverride: String? = null): GaiaPacket? {
        val hostMac = resolveHostMac(hostMacOverride)
        val macBytes = runCatching { VivoPayloadCodecs.encodeMac(hostMac) }.getOrElse { ByteArray(6) }
        val ack = sendVivo(VivoCommand.SET_DUAL_CONNECTION_ENABLE, macBytes + byteArrayOf(if (enabled) 1 else 0))
        if (ack?.ackStatus == GaiaAckStatus.SUCCESS && ack.ackData.isEmpty()) {
            _state.update { it.copy(dualConnectionEnabled = enabled) }
        }
        return ack
    }

    /**
     * 0x014A: N * (mac[6] + connectFlag[1]), with local host entry placed FIRST (flag = 1),
     * matching LH3/a in official APK.
     */
    suspend fun setDualDeviceConnection(targetMac: String, connect: Boolean, hostMacOverride: String? = null): GaiaPacket? {
        val hostMac = resolveHostMac(hostMacOverride)
        val current = _state.value.dualDevices
        val pairs = mutableListOf<Pair<String, Boolean>>()
        var hasHost = false

        for (d in current) {
            if (d.mac.equals(hostMac, ignoreCase = true) && !d.mac.equals(targetMac, ignoreCase = true)) {
                hasHost = true
                pairs.add(0, d.mac to true)
            } else if (d.mac.equals(targetMac, ignoreCase = true)) {
                pairs.add(d.mac to connect)
            } else {
                pairs.add(d.mac to d.connected)
            }
        }
        if (!hasHost && !hostMac.equals("00:00:00:00:00:00", ignoreCase = true) && !hostMac.equals(targetMac, ignoreCase = true)) {
            pairs.add(0, hostMac to true)
        }
        if (pairs.none { it.first.equals(targetMac, ignoreCase = true) }) {
            pairs.add(targetMac to connect)
        }

        val buf = ByteArray(pairs.size * 7)
        pairs.forEachIndexed { idx, (mac, flag) ->
            VivoPayloadCodecs.encodeMac(mac).copyInto(buf, idx * 7)
            buf[idx * 7 + 6] = if (flag) 1 else 0
        }

        return sendVivo(VivoCommand.SET_DUAL_DEVICES_STATE, buf).also {
            sendVivo(VivoCommand.GET_DUAL_ALL_DEVICES)
        }
    }

    private fun resolveHostMac(overrideMac: String?): String {
        if (!overrideMac.isNullOrBlank() && overrideMac != "02:00:00:00:00:00") return overrideMac
        val st = _state.value
        if (st.localHostMac.isNotBlank() && st.localHostMac != "00:00:00:00:00:00" && st.localHostMac != "02:00:00:00:00:00") {
            return st.localHostMac
        }
        return "00:00:00:00:00:00"
    }

    suspend fun sendRawVivo(opcode: Int, payload: ByteArray = ByteArray(0)): GaiaPacket? =
        sendCommand(GaiaConstants.VENDOR_VIVO, opcode, payload)

    private suspend fun sendVivo(cmd: VivoCommand, payload: ByteArray = ByteArray(0)): GaiaPacket? =
        sendCommand(GaiaConstants.VENDOR_VIVO, cmd.opcode, payload)

    private suspend fun sendCommand(
        vendorId: Int,
        opcode: Int,
        payload: ByteArray = ByteArray(0),
        timeoutMs: Long = 2000L,
    ): GaiaPacket? {
        val t = transport ?: return null
        if (!t.isConnected) return null

        val pkt = GaiaPacket(vendorId, opcode, payload)
        val key = vendorId to opcode
        val deferred = CompletableDeferred<GaiaPacket>()

        pendingMutex.withLock { pending[key] = deferred }
        appendLog("TX", pkt)

        try {
            sendMutex.withLock {
                t.send(pkt.encode())
            }
        } catch (e: Throwable) {
            pendingMutex.withLock { pending.remove(key) }
            throw e
        }

        val response = withTimeoutOrNull(timeoutMs) { deferred.await() }
        pendingMutex.withLock { pending.remove(key) }
        return response
    }

    private suspend fun onPacketReceived(pkt: GaiaPacket) {
        appendLog("RX", pkt)

        // Handle BOTH solicited ACKs (with 1-byte status prefix) AND unsolicited earbud push reports
        if (pkt.vendorId == GaiaConstants.VENDOR_VIVO) {
            if (!pkt.isAck) {
                applyVivoData(pkt.baseCommand, pkt.payload)
            } else if (pkt.ackStatus == GaiaAckStatus.SUCCESS) {
                applyVivoData(pkt.baseCommand, pkt.ackData)
            }
        }

        if (pkt.isAck) {
            val key = pkt.vendorId to pkt.baseCommand
            pendingMutex.withLock {
                pending[key]?.complete(pkt)
            }
        }
    }

    private fun applyVivoData(opcode: Int, data: ByteArray) {
        val cmd = VivoCommand.fromOpcode(opcode) ?: return
        _state.update { s ->
            when (cmd) {
                VivoCommand.GET_BATTERY -> VivoPayloadCodecs.parseBattery(data)?.let { s.copy(battery = it) } ?: s
                VivoCommand.GET_VERSION -> {
                    val v = VivoPayloadCodecs.parseVersion(data) ?: return@update s
                    s.copy(version = v, modelConfig = modelDb.getById(v.modelId) ?: s.modelConfig)
                }
                VivoCommand.GET_EAR_STATE ->
                    if (data.isNotEmpty()) s.copy(earWear = EarWearState(data[0].toInt() and 0x0F)) else s
                VivoCommand.GET_PEER_MAC ->
                    if (data.size >= 6) s.copy(peerMac = VivoPayloadCodecs.formatMac(data.copyOfRange(0, 6))) else s
                VivoCommand.GET_SERIAL_NUMBER ->
                    s.copy(serialNumber = data.take(18).toByteArray().decodeToString().trim('\u0000', ' '))
                VivoCommand.GET_PLATFORM_PROJECT -> {
                    if (data.isEmpty()) return@update s
                    val projLen = data[0].toInt() and 0xFF
                    if (1 + projLen > data.size) return@update s
                    val proj = data.copyOfRange(1, 1 + projLen).decodeToString()
                    var plat = s.platformName
                    val pOff = 1 + projLen
                    if (pOff < data.size) {
                        val platLen = data[pOff].toInt() and 0xFF
                        if (pOff + 1 + platLen <= data.size) {
                            plat = data.copyOfRange(pOff + 1, pOff + 1 + platLen).decodeToString()
                        }
                    }
                    s.copy(projectName = proj, platformName = plat)
                }
                VivoCommand.GET_NOISE_CONTROL, VivoCommand.SET_NOISE_CONTROL -> {
                    if (data.size < 2) return@update s
                    val rawMode = data[0].toInt() and 0xFF
                    val rawDepth = data[1].toInt() and 0xFF
                    if (rawMode == NoiseMode.ERROR_WEAR_BOTH.code && rawDepth == 0) {
                        s.copy(noiseWearBothWarning = true)
                    } else {
                        val mode = NoiseMode.fromCode(rawMode)
                        val depth = AncDepth.fromCode(rawDepth)
                        val trans = if (data.size >= 3) TransparentEffect.fromCode(data[2].toInt() and 0xFF) else s.transparentEffect
                        s.copy(noiseMode = mode, ancDepth = depth, transparentEffect = trans, noiseWearBothWarning = false)
                    }
                }
                VivoCommand.GET_ANC_MODE_LEGACY, VivoCommand.SET_ANC_MODE_LEGACY ->
                    if (data.isNotEmpty()) s.copy(noiseMode = NoiseMode.fromCode(data[0].toInt() and 0xFF)) else s
                VivoCommand.GET_WIND_NOISE_REDUCTION, VivoCommand.SET_WIND_NOISE_REDUCTION ->
                    if (data.isNotEmpty()) s.copy(windNoiseReduction = data[0].toInt() != 0) else s
                VivoCommand.GET_AUDIO_EFFECT, VivoCommand.SET_AUDIO_EFFECT ->
                    if (data.isNotEmpty()) s.copy(audioEffect = AudioEffect.fromCode(data[0].toInt() and 0xFF)) else s
                VivoCommand.GET_SPATIAL_AUDIO, VivoCommand.SET_SPATIAL_AUDIO -> {
                    val m = when {
                        data.size >= 2 -> if (data[0].toInt() == 0) 0 else data[1].toInt() and 0xFF
                        data.size == 1 -> data[0].toInt() and 0xFF
                        else -> return@update s
                    }
                    s.copy(spatialAudioMode = SpatialAudioMode.fromCode(m))
                }
                VivoCommand.GET_LOW_LATENCY_GAMING, VivoCommand.SET_LOW_LATENCY_GAMING ->
                    if (data.isNotEmpty()) s.copy(lowLatencyGaming = data[0].toInt() != 0) else s
                VivoCommand.GET_WEAR_MONITOR, VivoCommand.SET_WEAR_MONITOR ->
                    if (data.isNotEmpty()) s.copy(wearMonitor = data[0].toInt() != 0) else s
                VivoCommand.GET_AUTO_PLAY, VivoCommand.SET_AUTO_PLAY ->
                    if (data.isNotEmpty()) s.copy(autoPlay = data[0].toInt() != 0) else s
                VivoCommand.GET_HEARING_PROTECTION, VivoCommand.SET_HEARING_PROTECTION ->
                    if (data.isNotEmpty()) s.copy(hearingProtection = data[0].toInt() != 0) else s
                VivoCommand.GET_HQ_CODEC_CONFIG ->
                    if (data.isNotEmpty()) s.copy(hqCodecConfigMask = data[0].toInt() and 0xFF) else s
                VivoCommand.GET_HQ_CODEC, VivoCommand.SET_HQ_CODEC ->
                    if (data.isNotEmpty()) s.copy(hqCodecPreference = data[0].toInt() and 0xFF) else s
                VivoCommand.GET_HQ_CODEC_CURRENT ->
                    if (data.isNotEmpty()) s.copy(hqCurrentCodec = data[0].toInt() and 0xFF) else s
                VivoCommand.GET_DOUBLE_CLICK, VivoCommand.SET_DOUBLE_CLICK -> {
                    // Strip bit 4 (0x10) on right-ear byte as returned by real earbud firmware
                    if (data.size >= 2) {
                        s.copy(
                            doubleClickLeft = DoubleClickAction.fromCode(data[0].toInt() and 0x0F),
                            doubleClickRight = DoubleClickAction.fromCode(data[1].toInt() and 0x0F),
                        )
                    } else s
                }
                VivoCommand.GET_PRESS_GESTURE, VivoCommand.SET_PRESS_GESTURE -> {
                    if (data.size >= 3) {
                        val type = data[0].toInt() and 0xFF
                        val l = data[1].toInt() and 0xFF
                        val r = data[2].toInt() and 0xFF
                        if (type == 0x06) {
                            s.copy(triplePressLeft = TriplePressAction.fromCode(l), triplePressRight = TriplePressAction.fromCode(r))
                        } else {
                            s.copy(longPressLeft = LongPressAction.fromCode(l), longPressRight = LongPressAction.fromCode(r))
                        }
                    } else s
                }
                VivoCommand.GET_VOLUME_SLIDE, VivoCommand.SET_VOLUME_SLIDE ->
                    if (data.isNotEmpty()) s.copy(volumeSlide = VolumeSlideMode.fromCode(data[0].toInt() and 0xFF)) else s
                VivoCommand.GET_QUICK_TOUCH_BUTTON, VivoCommand.SET_QUICK_TOUCH_BUTTON ->
                    if (data.size >= 2) {
                        s.copy(
                            quickTouchType = data[0].toInt() and 0xFF,
                            quickTouchMask = data[1].toInt() and 0xFF,
                        )
                    } else s
                VivoCommand.GET_FIT_TEST, VivoCommand.SET_FIT_TEST ->
                    if (data.size >= 3) {
                        s.copy(
                            fitTestStatus = data[0].toInt() and 0xFF,
                            fitTestLeft = data[1].toInt() and 0xFF,
                            fitTestRight = data[2].toInt() and 0xFF,
                        )
                    } else s
                VivoCommand.GET_DUAL_CONNECTION_ENABLE ->
                    if (data.isNotEmpty()) s.copy(dualConnectionEnabled = data[0].toInt() != 0) else s
                VivoCommand.SET_DUAL_CONNECTION_ENABLE ->
                    if (data.size >= 7) s.copy(dualConnectionEnabled = data[6].toInt() != 0) else s
                VivoCommand.GET_DUAL_ALL_DEVICES ->
                    s.copy(dualDevices = VivoPayloadCodecs.parseDualDevices(data))
                VivoCommand.REPORT_DUAL_CONNECT_RESULT -> {
                    if (data.size >= 7) {
                        val mac = VivoPayloadCodecs.formatMac(data.copyOfRange(0, 6))
                        val isConn = (data[6].toInt() and 0xFF) == 1
                        s.copy(
                            dualDevices = s.dualDevices.map { d ->
                                if (d.mac.equals(mac, ignoreCase = true)) d.copy(connected = isConn) else d
                            }
                        )
                    } else s
                }
                else -> s
            }
        }
    }

    private fun appendLog(dir: String, pkt: GaiaPacket) {
        val name = if (pkt.vendorId == GaiaConstants.VENDOR_QUALCOMM && pkt.baseCommand == GaiaConstants.CMD_GET_API_VERSION) {
            "QCOM_GET_API_VERSION"
        } else {
            VivoCommand.fromOpcode(pkt.baseCommand)?.name ?: "0x${pkt.baseCommand.toString(16).uppercase()}"
        }
        val entry = ProtocolLogEntry(
            direction = dir,
            vendorId = pkt.vendorId,
            commandId = pkt.commandId,
            commandName = name,
            hex = pkt.toHex(),
            ackStatus = pkt.ackStatus?.label,
        )
        _logs.update { (it + entry).takeLast(200) }
    }
}
