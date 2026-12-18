package com.vivotws.protocol

import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow

/**
 * Platform-agnostic Bluetooth RFCOMM transport abstraction.
 * Android implements this via BluetoothSocket; Windows/Desktop can implement via Winsock2/JNI.
 */
interface TwsTransport {
    val isConnected: Boolean
    val deviceName: String
    val deviceAddress: String
    val isSimulator: Boolean get() = false
    val incomingChunks: Flow<ByteArray>

    suspend fun connect()
    suspend fun disconnect()
    suspend fun send(data: ByteArray)
}

/**
 * Full offline GAIA simulator supporting all 51 vivo/iQOO TWS models,
 * including Monster Sound (0x0118 -> 4) and HQ codec telemetry (0x0256 / 0x0258).
 */
class MockTwsTransport(
    private val modelId: Int = 120,
    override val deviceName: String = "vivo TWS 4 (模擬器)",
    override val deviceAddress: String = "1C:7A:43:7B:D2:8B",
) : TwsTransport {

    private val _incoming = MutableSharedFlow<ByteArray>(
        replay = 0,
        extraBufferCapacity = 64,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    override val incomingChunks: Flow<ByteArray> = _incoming.asSharedFlow()
    override var isConnected: Boolean = false
        private set
    override val isSimulator: Boolean = true

    private val parser = GaiaStreamParser()

    // Simulated earbud internal state
    private var noiseMode = NoiseMode.ANC.code
    private var ancDepth = AncDepth.DEEP.code
    private var transEffect = TransparentEffect.STANDARD.code
    private var windNoise = 0
    private var audioEffect = AudioEffect.MONSTER_SOUND.code
    private var spatialMode = SpatialAudioMode.OFF.code
    private var lowLatency = 1
    private var wearMonitor = 1
    private var autoPlay = 1
    private var hearingProtection = 1
    private var hqCodecPref = 3 // LDAC
    private var hqCurrentCodec = 3 // LDAC
    private var hqCodecConfigMask = 0x0E // AAC | LDAC | aptX Adaptive/Lossless
    private var doubleClickLeft = DoubleClickAction.PLAY_PAUSE.code
    private var doubleClickRight = DoubleClickAction.NEXT_TRACK.code
    private var longPressLeft = LongPressAction.ANC_OFF_TRANS.code
    private var longPressRight = LongPressAction.ANC_OFF_TRANS.code
    private var triplePressLeft = TriplePressAction.PREV_TRACK.code
    private var triplePressRight = TriplePressAction.NEXT_TRACK.code
    private var volumeSlide = VolumeSlideMode.BOTH.code
    private var quickTouchMask = 0x07
    private var dualEnabled = 1
    private val dualDevices = mutableListOf(
        DualDeviceInfo("AA:BB:CC:11:22:33", 0x5A020C, true, "vivo X100 Pro"),
        DualDeviceInfo("DD:EE:FF:44:55:66", 0x240404, true, "Windows PC"),
    )

    override suspend fun connect() {
        parser.reset()
        isConnected = true
    }

    override suspend fun disconnect() {
        isConnected = false
    }

    override suspend fun send(data: ByteArray) {
        if (!isConnected) return
        for (pkt in parser.feed(data)) {
            handlePacket(pkt)?.let { ack -> _incoming.emit(ack.encode()) }
        }
    }

    private fun handlePacket(pkt: GaiaPacket): GaiaPacket? {
        if (pkt.vendorId == GaiaConstants.VENDOR_QUALCOMM && pkt.commandId == GaiaConstants.CMD_GET_API_VERSION) {
            return GaiaPacket.ack(
                GaiaConstants.VENDOR_QUALCOMM,
                GaiaConstants.CMD_GET_API_VERSION,
                GaiaAckStatus.SUCCESS,
                byteArrayOf(0x03, 0x02, 0x01),
            )
        }
        if (pkt.vendorId != GaiaConstants.VENDOR_VIVO) {
            return GaiaPacket.ack(pkt.vendorId, pkt.baseCommand, GaiaAckStatus.COMMAND_NOT_SUPPORTED)
        }

        val cmd = VivoCommand.fromOpcode(pkt.baseCommand)
            ?: return GaiaPacket.ack(GaiaConstants.VENDOR_VIVO, pkt.baseCommand, GaiaAckStatus.COMMAND_NOT_SUPPORTED)
        val p = pkt.payload

        val data: ByteArray = when (cmd) {
            VivoCommand.GET_BATTERY -> byteArrayOf(88, 84, 72, 0x04) // Box charging
            VivoCommand.GET_VERSION -> byteArrayOf(
                0x04, 0x12, 0x01, 0x04, 0x12, 0x01,
                (modelId and 0xFF).toByte(), 0x10, 0x01,
            )
            VivoCommand.GET_EAR_STATE -> byteArrayOf(0x0C) // Both in ear
            VivoCommand.GET_PEER_MAC -> VivoPayloadCodecs.encodeMac(deviceAddress)
            VivoCommand.GET_SERIAL_NUMBER -> "SIMVIVO2026TWS0001".encodeToByteArray()
            VivoCommand.GET_PLATFORM_PROJECT -> {
                val proj = "DPD2327A".encodeToByteArray()
                val plat = "QCC5181".encodeToByteArray()
                byteArrayOf(proj.size.toByte()) + proj + byteArrayOf(plat.size.toByte()) + plat
            }
            VivoCommand.GET_SUPPORT_FEATURES_V1 -> byteArrayOf(0xFF.toByte())
            VivoCommand.GET_SUPPORT_FEATURES_V2 -> byteArrayOf(
                2, 5, 3, 4, 5, 4, 9, 2, 12, 2, 17, 1, 18, 1, 20, 1, 21, 1,
            )
            VivoCommand.GET_CALL_NOISE_REDUCTION -> byteArrayOf(1)

            VivoCommand.GET_NOISE_CONTROL -> byteArrayOf(noiseMode.toByte(), ancDepth.toByte(), transEffect.toByte())
            VivoCommand.SET_NOISE_CONTROL -> {
                if (p.isNotEmpty()) noiseMode = p[0].toInt() and 0xFF
                if (p.size >= 2) ancDepth = p[1].toInt() and 0xFF
                if (p.size >= 3) transEffect = p[2].toInt() and 0xFF
                byteArrayOf(noiseMode.toByte(), ancDepth.toByte(), transEffect.toByte())
            }
            VivoCommand.GET_WIND_NOISE_REDUCTION -> byteArrayOf(windNoise.toByte())
            VivoCommand.SET_WIND_NOISE_REDUCTION -> {
                if (p.isNotEmpty()) windNoise = p[0].toInt() and 0xFF
                byteArrayOf(windNoise.toByte())
            }
            VivoCommand.GET_AUDIO_EFFECT -> byteArrayOf(audioEffect.toByte())
            VivoCommand.SET_AUDIO_EFFECT -> {
                if (p.isNotEmpty()) audioEffect = p[0].toInt() and 0xFF
                byteArrayOf(audioEffect.toByte())
            }
            VivoCommand.GET_SPATIAL_AUDIO -> byteArrayOf(if (spatialMode > 0) 1 else 0, spatialMode.toByte())
            VivoCommand.SET_SPATIAL_AUDIO -> {
                spatialMode = if (p.size >= 2) p[1].toInt() and 0xFF else if (p.isNotEmpty()) p[0].toInt() and 0xFF else 0
                byteArrayOf(if (spatialMode > 0) 1 else 0, spatialMode.toByte())
            }
            VivoCommand.GET_LOW_LATENCY_GAMING -> byteArrayOf(lowLatency.toByte())
            VivoCommand.SET_LOW_LATENCY_GAMING -> {
                if (p.isNotEmpty()) lowLatency = p[0].toInt() and 0xFF
                byteArrayOf(lowLatency.toByte())
            }
            VivoCommand.GET_HQ_CODEC_CONFIG -> byteArrayOf(hqCodecConfigMask.toByte())
            VivoCommand.GET_HQ_CODEC -> byteArrayOf(hqCodecPref.toByte())
            VivoCommand.SET_HQ_CODEC -> {
                if (p.isNotEmpty()) {
                    hqCodecPref = p[0].toInt() and 0xFF
                    hqCurrentCodec = hqCodecPref
                }
                byteArrayOf(hqCodecPref.toByte())
            }
            VivoCommand.GET_HQ_CODEC_CURRENT -> byteArrayOf(hqCurrentCodec.toByte())
            VivoCommand.GET_WEAR_MONITOR -> byteArrayOf(wearMonitor.toByte())
            VivoCommand.SET_WEAR_MONITOR -> {
                if (p.isNotEmpty()) wearMonitor = p[0].toInt() and 0xFF
                byteArrayOf(wearMonitor.toByte())
            }
            VivoCommand.GET_AUTO_PLAY -> byteArrayOf(autoPlay.toByte())
            VivoCommand.SET_AUTO_PLAY -> {
                if (p.isNotEmpty()) autoPlay = p[0].toInt() and 0xFF
                byteArrayOf(autoPlay.toByte())
            }
            VivoCommand.GET_HEARING_PROTECTION -> byteArrayOf(hearingProtection.toByte())
            VivoCommand.SET_HEARING_PROTECTION -> {
                if (p.isNotEmpty()) hearingProtection = p[0].toInt() and 0xFF
                byteArrayOf(hearingProtection.toByte())
            }
            VivoCommand.GET_DOUBLE_CLICK -> byteArrayOf(doubleClickLeft.toByte(), doubleClickRight.toByte())
            VivoCommand.SET_DOUBLE_CLICK -> {
                if (p.isNotEmpty()) {
                    val v = p[0].toInt() and 0xFF
                    if ((v and 0x10) != 0) doubleClickRight = v and 0x0F else doubleClickLeft = v and 0x0F
                }
                byteArrayOf(doubleClickLeft.toByte(), doubleClickRight.toByte())
            }
            VivoCommand.GET_PRESS_GESTURE -> {
                val type = if (p.isNotEmpty()) p[0].toInt() and 0xFF else 0x05
                if (type == 0x06) byteArrayOf(0x06, triplePressLeft.toByte(), triplePressRight.toByte())
                else byteArrayOf(0x05, longPressLeft.toByte(), longPressRight.toByte())
            }
            VivoCommand.SET_PRESS_GESTURE -> {
                if (p.size >= 3) {
                    val type = p[0].toInt() and 0xFF
                    val l = p[1].toInt() and 0xFF
                    val r = p[2].toInt() and 0xFF
                    if (type == 0x06) {
                        triplePressLeft = l; triplePressRight = r
                    } else {
                        longPressLeft = l; longPressRight = r
                    }
                }
                p
            }
            VivoCommand.GET_VOLUME_SLIDE -> byteArrayOf(volumeSlide.toByte())
            VivoCommand.SET_VOLUME_SLIDE -> {
                if (p.isNotEmpty()) volumeSlide = p[0].toInt() and 0xFF
                byteArrayOf(volumeSlide.toByte())
            }
            VivoCommand.GET_QUICK_TOUCH_BUTTON -> byteArrayOf(0x01, quickTouchMask.toByte())
            VivoCommand.SET_QUICK_TOUCH_BUTTON -> {
                if (p.size >= 2) quickTouchMask = p[1].toInt() and 0xFF
                byteArrayOf(0x01, quickTouchMask.toByte())
            }
            VivoCommand.GET_DUAL_CONNECTION_ENABLE -> byteArrayOf(dualEnabled.toByte())
            VivoCommand.SET_DUAL_CONNECTION_ENABLE -> {
                if (p.size >= 7) dualEnabled = p[6].toInt() and 0xFF
                p
            }
            VivoCommand.GET_DUAL_ALL_DEVICES -> {
                val out = mutableListOf(dualDevices.size.toByte())
                for (d in dualDevices) {
                    out.addAll(VivoPayloadCodecs.encodeMac(d.mac).toList())
                    out.add(((d.cod shr 16) and 0xFF).toByte())
                    out.add(((d.cod shr 8) and 0xFF).toByte())
                    out.add((d.cod and 0xFF).toByte())
                    out.add(if (d.connected) 1 else 0)
                    val nb = d.name.encodeToByteArray()
                    out.add(nb.size.toByte())
                    out.addAll(nb.toList())
                }
                out.toByteArray()
            }
            VivoCommand.SET_DUAL_DEVICES_STATE -> {
                var i = 0
                while (i + 7 <= p.size) {
                    val mac = VivoPayloadCodecs.formatMac(p.copyOfRange(i, i + 6))
                    val flag = (p[i + 6].toInt() and 0xFF) != 0
                    val idx = dualDevices.indexOfFirst { it.mac.equals(mac, ignoreCase = true) }
                    if (idx >= 0) dualDevices[idx] = dualDevices[idx].copy(connected = flag)
                    i += 7
                }
                ByteArray(0)
            }
            VivoCommand.GET_FIT_TEST, VivoCommand.SET_FIT_TEST -> byteArrayOf(2, 0, 0) // Complete, Good/Good
            VivoCommand.SET_AUDIO_PLAY_STATE,
            VivoCommand.SET_AUDIO_PLAY_LEGACY,
            VivoCommand.SET_DEVICE_NAME,
            VivoCommand.SYNC_DATETIME,
            -> ByteArray(0)
            else -> ByteArray(0)
        }
        return GaiaPacket.ack(GaiaConstants.VENDOR_VIVO, pkt.baseCommand, GaiaAckStatus.SUCCESS, data)
    }
}
