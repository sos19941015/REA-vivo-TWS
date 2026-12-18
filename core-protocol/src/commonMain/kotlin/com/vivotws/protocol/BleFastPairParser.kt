package com.vivotws.protocol

/**
 * Passive BLE Fast Pair battery broadcast parser (TwsParserV1 / Lw0/a).
 * Matches Service Data (0x16) or Manufacturer Data (0xFF) with UUID16 0x8486 or 0x0837.
 */
data class BleFastPairBroadcast(
    val address: String,
    val rssi: Int,
    val uuid16: Int,
    val modelId: Int,
    val modelName: String,
    val leftBattery: Int,
    val rightBattery: Int,
    val boxBattery: Int,
    val chargeState: Int,
    val pairingState: Int,
    val caseStatus: Int,
) {
    val leftCharging: Boolean get() = (chargeState and 0x01) != 0
    val rightCharging: Boolean get() = (chargeState and 0x02) != 0
    val boxCharging: Boolean get() = (chargeState and 0x04) != 0
}

object BleFastPairParser {
    const val UUID16_VIVO_FASTPAIR = 0x8486
    const val UUID16_VIVO_GAIA = 0x0837

    /**
     * Parse section payload starting at UUID16 (LE), i.e. without AD length/type prefix.
     * Minimum length: 16 bytes (offsets 0..15).
     */
    fun parseSection(
        section: ByteArray,
        address: String = "",
        rssi: Int = 0,
        modelResolver: (Int) -> String = { "vivo TWS ($it)" },
    ): BleFastPairBroadcast? {
        if (section.size < 16) return null
        val uuid16 = (section[0].toInt() and 0xFF) or ((section[1].toInt() and 0xFF) shl 8)
        if (uuid16 != UUID16_VIVO_FASTPAIR && uuid16 != UUID16_VIVO_GAIA) return null

        val flags = section[10].toInt() and 0xFF
        val pairingState = (flags shr 3) and 0x03
        val caseStatus = flags and 0x07
        val boxBat = section[11].toInt()
        val rightBat = section[12].toInt()
        val leftBat = section[13].toInt()
        val chargeState = section[14].toInt() and 0xFF
        val modelId = section[15].toInt() and 0xFF

        return BleFastPairBroadcast(
            address = address,
            rssi = rssi,
            uuid16 = uuid16,
            modelId = modelId,
            modelName = modelResolver(modelId),
            leftBattery = leftBat,
            rightBattery = rightBat,
            boxBattery = boxBat,
            chargeState = chargeState,
            pairingState = pairingState,
            caseStatus = caseStatus,
        )
    }
}
