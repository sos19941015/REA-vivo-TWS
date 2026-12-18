package com.vivotws.protocol

/**
 * Audio codec specs (GAIA 0x0258 / 0x0257 / 0x0256) + OS A2DP / LE Audio (LC3) summary.
 * Verified from Lt5/c.t(I), LW5/e.G(I), and resources.arsc.
 */
data class HqCodecSpec(
    val code: Int,
    val name: String,
    val label: String,
    val btBitrate: String,
    val maxSpec: String,
)

object AudioCodecCatalog {
    val SPECS: Map<Int, HqCodecSpec> = mapOf(
        0 to HqCodecSpec(0, "SBC", "SBC (標準)", "~328 kbps", "16-bit / 48 kHz"),
        1 to HqCodecSpec(1, "aptX Adaptive", "aptX Adaptive", "279–860 kbps (動態)", "24-bit / 96 kHz"),
        2 to HqCodecSpec(2, "aptX Lossless", "aptX Lossless", "最高 1200 kbps (無損)", "16-bit / 44.1 kHz"),
        3 to HqCodecSpec(3, "LDAC", "LDAC", "330 / 660 / 990 kbps", "24-bit / 96 kHz"),
        4 to HqCodecSpec(4, "AAC", "AAC", "~256 kbps", "16-bit / 48 kHz"),
    )

    /** Parse 0x0256 (GET_HQ_CODEC_CONFIG) 1-byte bitmask. */
    fun parseSupportedMask(mask: Int): List<String> {
        val supported = mutableListOf("SBC")
        if ((mask and 0x02) != 0) supported.add("AAC")
        if ((mask and 0x04) != 0) supported.add("LDAC")
        if ((mask and 0x08) != 0) supported.add("aptX Adaptive / Lossless")
        return supported
    }
}

/** Platform-agnostic OS audio endpoint info (Android A2DP/LE Audio or Windows MMDevices). */
data class OsAudioEndpointInfo(
    val mac: String = "",
    val codecName: String = "",
    val btBitrate: String = "",
    val sampleRateHz: Int = 0,
    val bitDepth: Int = 0,
    val channels: Int = 2,
    val isLeAudio: Boolean = false,
    val sourceLabel: String = "",
) {
    val pcmBitrateKbps: Int
        get() = if (sampleRateHz > 0 && bitDepth > 0 && channels > 0) {
            (sampleRateHz * bitDepth * channels) / 1000
        } else 0

    val formatDisplay: String
        get() {
            if (sampleRateHz <= 0) return "--"
            val khz = sampleRateHz / 1000.0
            val khzStr = if (sampleRateHz % 1000 == 0) "${sampleRateHz / 1000}" else "$khz"
            val chStr = if (channels == 2) "立體聲" else "${channels}ch"
            return "$khzStr kHz · $bitDepth-bit · $chStr"
        }

    val hasConcreteCodec: Boolean
        get() = codecName.isNotBlank() && !codecName.startsWith("A2DP", ignoreCase = true)
}

data class AudioCodecSummary(
    val codecCode: Int = -1,
    val codecName: String = "--",
    val btBitrate: String = "--",
    val source: String = "尚未偵測到作用中音訊",
    val formatDisplay: String = "--",
    val pcmBitrateKbps: Int = 0,
    val isLeAudio: Boolean = false,
    val supportedCodecs: List<String> = emptyList(),
)

fun buildAudioCodecSummary(
    earbudCurrentCodec: Int = -1,
    earbudCodecConfigMask: Int = 0,
    osAudio: OsAudioEndpointInfo? = null,
    earbudCodecPreference: Int = -1,
): AudioCodecSummary {
    val supported = if (earbudCodecConfigMask > 0) {
        AudioCodecCatalog.parseSupportedMask(earbudCodecConfigMask)
    } else emptyList()

    // 1. OS active LE Audio (LC3)
    if (osAudio != null && osAudio.isLeAudio) {
        return AudioCodecSummary(
            codecCode = earbudCurrentCodec,
            codecName = osAudio.codecName.ifEmpty { "LC3 (LE Audio)" },
            btBitrate = osAudio.btBitrate.ifEmpty { "160–320 kbps" },
            source = osAudio.sourceLabel.ifEmpty { "系統 LE Audio 偵測" },
            formatDisplay = osAudio.formatDisplay,
            pcmBitrateKbps = osAudio.pcmBitrateKbps,
            isLeAudio = true,
            supportedCodecs = supported,
        )
    }

    // 2. Earbud live telemetry via 0x0258 (GET_HQ_CODEC_CURRENT)
    val currentSpec = AudioCodecCatalog.SPECS[earbudCurrentCodec]
    if (currentSpec != null) {
        return AudioCodecSummary(
            codecCode = earbudCurrentCodec,
            codecName = currentSpec.name,
            btBitrate = currentSpec.btBitrate,
            source = "耳機即時回報",
            formatDisplay = osAudio?.formatDisplay?.takeIf { it != "--" } ?: currentSpec.maxSpec,
            pcmBitrateKbps = osAudio?.pcmBitrateKbps ?: 0,
            isLeAudio = false,
            supportedCodecs = supported,
        )
    }

    // 3. OS concrete A2DP codec (e.g. LDAC / aptX / AAC / SBC from BluetoothCodecConfig)
    if (osAudio != null && osAudio.hasConcreteCodec) {
        return AudioCodecSummary(
            codecCode = -1,
            codecName = osAudio.codecName,
            btBitrate = osAudio.btBitrate.ifEmpty { "--" },
            source = osAudio.sourceLabel.ifEmpty { "系統 A2DP 偵測" },
            formatDisplay = osAudio.formatDisplay,
            pcmBitrateKbps = osAudio.pcmBitrateKbps,
            isLeAudio = false,
            supportedCodecs = supported,
        )
    }

    // 4. Earbud configured HQ codec via 0x0257 (GET_HQ_CODEC) when 0x0258 is unavailable
    val prefSpec = AudioCodecCatalog.SPECS[earbudCodecPreference]
    if (prefSpec != null && earbudCodecPreference > 0) {
        return AudioCodecSummary(
            codecCode = earbudCodecPreference,
            codecName = prefSpec.name,
            btBitrate = prefSpec.btBitrate,
            source = "耳機編碼設定回報",
            formatDisplay = osAudio?.formatDisplay?.takeIf { it != "--" } ?: prefSpec.maxSpec,
            pcmBitrateKbps = osAudio?.pcmBitrateKbps ?: 0,
            isLeAudio = false,
            supportedCodecs = supported,
        )
    }

    // 5. Generic OS A2DP endpoint fallback
    if (osAudio != null && osAudio.codecName.isNotEmpty()) {
        return AudioCodecSummary(
            codecCode = -1,
            codecName = osAudio.codecName,
            btBitrate = osAudio.btBitrate.ifEmpty { "--" },
            source = osAudio.sourceLabel.ifEmpty { "系統音訊偵測" },
            formatDisplay = osAudio.formatDisplay,
            pcmBitrateKbps = osAudio.pcmBitrateKbps,
            isLeAudio = false,
            supportedCodecs = supported,
        )
    }

    return AudioCodecSummary(supportedCodecs = supported)
}
