package com.vivotws.protocol

/**
 * vivo / iQOO TWS Vendor (0x001B) GAIA commands, enums, and binary codecs.
 * All 6 DeepX Audio Effects (including Monster Sound) are unlocked for every model.
 */
object VivoUuids {
    const val GAIA_MAIN_NEO = "00000837-d102-11e1-9b23-00025b00a5a5"
    const val GAIA_MAIN_NEO_REVERSED = "a5a5005b-0200-239b-e111-02d137080000"
    const val SPP = "00001101-0000-1000-8000-00805f9b34fb"
    const val GAIA_LEGACY = "00001107-d102-11e1-9b23-00025b00a5a5"

    val RFCOMM_PRIORITY = listOf(GAIA_MAIN_NEO, GAIA_MAIN_NEO_REVERSED, SPP, GAIA_LEGACY)

    val VIVO_IDENTIFIERS = setOf(
        "8486eb03-d102-11e1-9b23-00025b00a5a5",
        "8486eb04-d102-11e1-9b23-00025b00a5a5",
        "8486ffff-d102-11e1-9b23-00025b00a5a5",
        GAIA_MAIN_NEO,
        GAIA_MAIN_NEO_REVERSED,
    )

    fun isVivoUuid(uuid: String): Boolean {
        val low = uuid.lowercase()
        return low in VIVO_IDENTIFIERS || low.startsWith("8486") || low.endsWith("86840000")
    }
}

enum class VivoCommand(val opcode: Int) {
    // --- SET (0x01xx) ---
    SET_DOUBLE_CLICK(0x0102),
    SET_WEAR_MONITOR(0x0103),
    SET_VOLUME_SLIDE(0x0106),
    SET_AUTO_PLAY(0x010B),
    SET_ANC_MODE_LEGACY(0x010C),
    SET_AUDIO_EFFECT(0x0118),
    SET_AUDIO_PLAY_STATE(0x0120),
    SET_NOISE_CONTROL(0x0130),
    SET_PRESS_GESTURE(0x0131),
    SET_FIT_TEST(0x0132),
    SET_DEVICE_NAME(0x0133),
    SET_SPATIAL_AUDIO(0x0139),
    SET_DUAL_DEVICES_STATE(0x014A),
    SET_DUAL_CONNECTION_ENABLE(0x014C),
    SET_QUICK_TOUCH_BUTTON(0x0150),
    SET_LOW_LATENCY_GAMING(0x0151),
    SET_HEARING_PROTECTION(0x0152),
    SET_HQ_CODEC(0x0157),
    SET_WIND_NOISE_REDUCTION(0x015E),

    // --- GET (0x02xx) ---
    GET_DOUBLE_CLICK(0x0202),
    GET_WEAR_MONITOR(0x0203),
    GET_VOLUME_SLIDE(0x0206),
    GET_BATTERY(0x0207),
    GET_VERSION(0x0209),
    GET_AUTO_PLAY(0x020B),
    GET_ANC_MODE_LEGACY(0x020C),
    GET_EAR_STATE(0x020D),
    GET_PEER_MAC(0x020F),
    GET_SERIAL_NUMBER(0x0215),
    SET_AUDIO_PLAY_LEGACY(0x0217),
    GET_AUDIO_EFFECT(0x0218),
    GET_PLATFORM_PROJECT(0x021B),
    GET_SUPPORT_FEATURES_V1(0x021C),
    GET_SUPPORT_FEATURES_V2(0x021D),
    GET_NOISE_CONTROL(0x0230),
    GET_PRESS_GESTURE(0x0231),
    GET_FIT_TEST(0x0232),
    GET_CALL_NOISE_REDUCTION(0x0234),
    GET_SPATIAL_AUDIO(0x0239),
    GET_DUAL_ALL_DEVICES(0x0249),
    REPORT_DUAL_CONNECT_RESULT(0x024B),
    GET_DUAL_CONNECTION_ENABLE(0x024C),
    GET_QUICK_TOUCH_BUTTON(0x0250),
    GET_LOW_LATENCY_GAMING(0x0251),
    GET_HEARING_PROTECTION(0x0252),
    GET_HQ_CODEC_CONFIG(0x0256),
    GET_HQ_CODEC(0x0257),
    GET_HQ_CODEC_CURRENT(0x0258),
    GET_WIND_NOISE_REDUCTION(0x025E),

    // --- Time sync ---
    SYNC_DATETIME(0x0509);

    companion object {
        fun fromOpcode(opcode: Int): VivoCommand? = entries.firstOrNull { it.opcode == opcode }
    }
}

enum class NoiseMode(val code: Int, val label: String) {
    ANC(0, "降噪"),
    OFF(1, "關閉"),
    TRANSPARENCY(2, "通透"),
    ERROR_WEAR_BOTH(3, "請配戴雙耳");

    companion object {
        fun fromCode(code: Int): NoiseMode = entries.firstOrNull { it.code == code } ?: OFF
    }
}

enum class AncDepth(val code: Int, val label: String) {
    STANDARD(0, "標準"),
    MILD(1, "輕度降噪"),
    DEEP(2, "深度降噪"),
    SMART(3, "智慧動態"),
    NORMAL(4, "均衡降噪"),
    AIRPLANE(5, "飛機"),
    METRO(6, "地鐵"),
    OFFICE(7, "辦公");

    companion object {
        fun fromCode(code: Int): AncDepth = entries.firstOrNull { it.code == code } ?: DEEP
    }
}

enum class TransparentEffect(val code: Int, val label: String) {
    STANDARD(1, "標準通透"),
    VOCAL_BOOST(2, "人聲增強"),
    HIGH_TRANSPARENCY(3, "高通透");

    companion object {
        fun fromCode(code: Int): TransparentEffect = entries.firstOrNull { it.code == code } ?: STANDARD
    }
}

/**
 * DeepX Audio Effect presets (0x0118 / 0x0218).
 * Monster Sound (code 4) is unlocked for ALL models regardless of brand config.
 */
enum class AudioEffect(val code: Int, val label: String) {
    STANDARD(0, "標準音效"),
    CLEAR_VOICE(1, "清澈人聲"),
    MEGA_BASS(2, "超重低音"),
    CLEAR_HIGH(3, "清亮高音"),
    MONSTER_SOUND(4, "Monster Sound"),
    AUDIOBOOK(5, "沉浸聽書");

    companion object {
        fun fromCode(code: Int): AudioEffect = entries.firstOrNull { it.code == code } ?: STANDARD
    }
}

enum class SpatialAudioMode(val code: Int, val label: String) {
    OFF(0, "關閉"),
    FIXED(1, "固定"),
    HEAD_TRACKING(2, "頭部追蹤");

    companion object {
        fun fromCode(code: Int): SpatialAudioMode = entries.firstOrNull { it.code == code } ?: OFF
    }
}

enum class DoubleClickAction(val code: Int, val label: String) {
    VOICE_ASSISTANT(0, "語音助手"),
    PLAY_PAUSE(1, "播放 / 暫停"),
    PREV_TRACK(2, "上一首"),
    NEXT_TRACK(3, "下一首"),
    TRANSLATE(5, "即時翻譯"),
    NONE(6, "無");

    companion object {
        fun fromCode(code: Int): DoubleClickAction = entries.firstOrNull { it.code == code } ?: NONE
    }
}

enum class LongPressAction(val code: Int, val label: String) {
    ANC_OFF(8, "降噪 / 關閉"),
    TRANS_OFF(9, "通透 / 關閉"),
    ANC_TRANS(10, "降噪 / 通透"),
    ANC_OFF_TRANS(11, "降噪 / 關閉 / 通透"),
    NONE(255, "無");

    companion object {
        fun fromCode(code: Int): LongPressAction = entries.firstOrNull { it.code == code } ?: NONE
    }
}

enum class TriplePressAction(val code: Int, val label: String) {
    VOICE_ASSISTANT(3, "語音助手"),
    TRANSLATE(5, "翻譯"),
    PREV_TRACK(6, "上一首"),
    NEXT_TRACK(7, "下一首"),
    NONE(255, "無");

    companion object {
        fun fromCode(code: Int): TriplePressAction = entries.firstOrNull { it.code == code } ?: NONE
    }
}

enum class VolumeSlideMode(val code: Int, val label: String) {
    OFF(0, "關閉"),
    LEFT(1, "僅左耳"),
    RIGHT(2, "僅右耳"),
    BOTH(3, "雙耳");

    companion object {
        fun fromCode(code: Int): VolumeSlideMode = entries.firstOrNull { it.code == code } ?: OFF
    }
}

data class BatteryStatus(
    val left: Int = -1,
    val right: Int = -1,
    val box: Int = -1,
    val chargeState: Int = 0,
) {
    val leftCharging: Boolean get() = (chargeState and 0x01) != 0
    val rightCharging: Boolean get() = (chargeState and 0x02) != 0
    val boxCharging: Boolean get() = (chargeState and 0x04) != 0
}

data class EarWearState(val raw: Int = 0) {
    val leftInCase: Boolean get() = (raw and 0x01) != 0
    val rightInCase: Boolean get() = (raw and 0x02) != 0
    val leftInEar: Boolean get() = (raw and 0x04) != 0
    val rightInEar: Boolean get() = (raw and 0x08) != 0
}

data class VersionInfo(
    val leftSw: Int = 0,
    val leftHw: Int = 0,
    val rightSw: Int = 0,
    val rightHw: Int = 0,
    val modelId: Int = -1,
    val boxSw: Int = 0,
    val boxHw: Int = 0,
) {
    val firmwareDisplay: String
        get() = if (leftSw == 0 && rightSw == 0) "--" else "L:$leftSw / R:$rightSw / Box:$boxSw"
}

data class DualDeviceInfo(
    val mac: String,
    val cod: Int,
    val connected: Boolean,
    val name: String,
)

object VivoPayloadCodecs {
    fun parseBattery(data: ByteArray): BatteryStatus? {
        if (data.size < 4) return null
        return BatteryStatus(
            left = data[0].toInt(),
            right = data[1].toInt(),
            box = data[2].toInt(),
            chargeState = data[3].toInt() and 0xFF,
        )
    }

    fun parseVersion(data: ByteArray): VersionInfo? {
        if (data.size < 9) return null
        val lSw = ((data[0].toInt() and 0xFF) shl 8) or (data[1].toInt() and 0xFF)
        val lHw = data[2].toInt() and 0xFF
        val rSw = ((data[3].toInt() and 0xFF) shl 8) or (data[4].toInt() and 0xFF)
        val rHw = data[5].toInt() and 0xFF
        val model = data[6].toInt() and 0xFF
        val boxSw = data[7].toInt() and 0xFF
        val boxHw = data[8].toInt() and 0xFF
        return VersionInfo(lSw, lHw, rSw, rHw, model, boxSw, boxHw)
    }

    fun parseDualDevices(data: ByteArray): List<DualDeviceInfo> {
        if (data.isEmpty()) return emptyList()
        val count = data[0].toInt() and 0xFF
        val out = mutableListOf<DualDeviceInfo>()
        var idx = 1
        repeat(count) {
            if (idx + 11 > data.size) return out
            val mac = formatMac(data.copyOfRange(idx, idx + 6))
            idx += 6
            val cod = ((data[idx].toInt() and 0xFF) shl 16) or
                ((data[idx + 1].toInt() and 0xFF) shl 8) or
                (data[idx + 2].toInt() and 0xFF)
            idx += 3
            val connected = (data[idx++].toInt() and 0xFF) != 0
            val nameLen = data[idx++].toInt() and 0xFF
            if (idx + nameLen > data.size) return out
            val name = data.copyOfRange(idx, idx + nameLen).decodeToString()
            idx += nameLen
            out.add(DualDeviceInfo(mac, cod, connected, name))
        }
        return out
    }

    fun encodeMac(mac: String): ByteArray {
        val parts = mac.split(":", "-")
        require(parts.size == 6) { "Invalid MAC address: $mac" }
        return ByteArray(6) { i -> parts[i].toInt(16).toByte() }
    }

    fun formatMac(bytes: ByteArray): String =
        bytes.joinToString(":") { b ->
            val v = b.toInt() and 0xFF
            val hi = "0123456789ABCDEF"[v ushr 4]
            val lo = "0123456789ABCDEF"[v and 0x0F]
            "$hi$lo"
        }

    fun encodeDoubleClick(isRight: Boolean, action: DoubleClickAction): ByteArray {
        val v = if (isRight) (action.code or 0x10) else (action.code and 0x0F)
        return byteArrayOf(v.toByte())
    }

    fun encodeDateTime(year: Int, month: Int, day: Int, hour: Int, minute: Int, second: Int): ByteArray =
        byteArrayOf(
            (year / 100).toByte(),
            (year % 100).toByte(),
            month.toByte(),
            day.toByte(),
            hour.toByte(),
            minute.toByte(),
            second.toByte(),
        )
}
