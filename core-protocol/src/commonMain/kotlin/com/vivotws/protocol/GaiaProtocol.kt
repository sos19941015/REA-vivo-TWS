package com.vivotws.protocol

/**
 * Qualcomm GAIA V1/V2 framing & stream parser (Big-Endian).
 * Reverse-engineered from com.vivo.vivotws (LX1/e, LX1/c, LX1/f, LY1/b, La2/b).
 */
object GaiaConstants {
    const val SOF: Int = 0xFF
    const val DEFAULT_VERSION: Int = 0x01
    const val FLAG_CHECKSUM: Int = 0x01
    const val FLAG_LENGTH_16BIT: Int = 0x02
    const val ACK_MASK: Int = 0x8000
    const val VENDOR_QUALCOMM: Int = 0x000A
    const val VENDOR_VIVO: Int = 0x001B
    const val CMD_GET_API_VERSION: Int = 0x0300
}

enum class GaiaAckStatus(val code: Int, val label: String) {
    SUCCESS(0x00, "SUCCESS"),
    COMMAND_NOT_SUPPORTED(0x01, "COMMAND_NOT_SUPPORTED"),
    NOT_AUTHENTICATED(0x02, "NOT_AUTHENTICATED"),
    INSUFFICIENT_RESOURCES(0x03, "INSUFFICIENT_RESOURCES"),
    AUTHENTICATING(0x04, "AUTHENTICATING"),
    INVALID_PARAMETER(0x05, "INVALID_PARAMETER"),
    INCORRECT_STATE(0x06, "INCORRECT_STATE"),
    IN_PROGRESS(0x07, "IN_PROGRESS"),
    UNKNOWN(-1, "UNKNOWN");

    companion object {
        fun fromCode(code: Int): GaiaAckStatus = entries.firstOrNull { it.code == code } ?: UNKNOWN
    }
}

data class GaiaPacket(
    val vendorId: Int,
    val commandId: Int,
    val payload: ByteArray = ByteArray(0),
    val version: Int = GaiaConstants.DEFAULT_VERSION,
    val useChecksum: Boolean = false,
) {
    val isAck: Boolean get() = (commandId and GaiaConstants.ACK_MASK) != 0
    val baseCommand: Int get() = commandId and 0x7FFF

    val ackStatus: GaiaAckStatus?
        get() = if (isAck && payload.isNotEmpty()) {
            GaiaAckStatus.fromCode(payload[0].toInt() and 0xFF)
        } else null

    val ackData: ByteArray
        get() = if (isAck && payload.size > 1) {
            payload.copyOfRange(1, payload.size)
        } else ByteArray(0)

    fun encode(): ByteArray {
        require(payload.size <= 65535) { "GAIA payload too large: ${payload.size}" }
        val use16BitLen = payload.size > 254
        val effectiveVersion = if (use16BitLen && version < 4) 4 else version
        var flags = 0
        if (useChecksum) flags = flags or GaiaConstants.FLAG_CHECKSUM
        if (use16BitLen) flags = flags or GaiaConstants.FLAG_LENGTH_16BIT

        val headerSize = if (use16BitLen) 9 else 8
        val totalSize = headerSize + payload.size + if (useChecksum) 1 else 0
        val out = ByteArray(totalSize)

        var idx = 0
        out[idx++] = GaiaConstants.SOF.toByte()
        out[idx++] = (effectiveVersion and 0xFF).toByte()
        out[idx++] = (flags and 0xFF).toByte()
        if (use16BitLen) {
            out[idx++] = ((payload.size shr 8) and 0xFF).toByte()
            out[idx++] = (payload.size and 0xFF).toByte()
        } else {
            out[idx++] = (payload.size and 0xFF).toByte()
        }
        out[idx++] = ((vendorId shr 8) and 0xFF).toByte()
        out[idx++] = (vendorId and 0xFF).toByte()
        out[idx++] = ((commandId shr 8) and 0xFF).toByte()
        out[idx++] = (commandId and 0xFF).toByte()
        payload.copyInto(out, idx)
        idx += payload.size

        if (useChecksum) {
            var xor = 0
            for (i in 0 until idx) {
                xor = xor xor (out[i].toInt() and 0xFF)
            }
            out[idx] = (xor and 0xFF).toByte()
        }
        return out
    }

    fun toHex(): String = encode().toHexString()

    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is GaiaPacket) return false
        return vendorId == other.vendorId &&
            commandId == other.commandId &&
            payload.contentEquals(other.payload) &&
            version == other.version &&
            useChecksum == other.useChecksum
    }

    override fun hashCode(): Int {
        var result = vendorId
        result = 31 * result + commandId
        result = 31 * result + payload.contentHashCode()
        result = 31 * result + version
        result = 31 * result + useChecksum.hashCode()
        return result
    }

    companion object {
        fun ack(
            vendorId: Int,
            baseCommand: Int,
            status: GaiaAckStatus = GaiaAckStatus.SUCCESS,
            data: ByteArray = ByteArray(0),
            version: Int = GaiaConstants.DEFAULT_VERSION,
            useChecksum: Boolean = false,
        ): GaiaPacket {
            val body = ByteArray(1 + data.size)
            body[0] = (status.code and 0xFF).toByte()
            data.copyInto(body, 1)
            return GaiaPacket(
                vendorId = vendorId,
                commandId = baseCommand or GaiaConstants.ACK_MASK,
                payload = body,
                version = version,
                useChecksum = useChecksum,
            )
        }
    }
}

/**
 * Stateful stream parser that handles fragmented RFCOMM reads, garbage resync,
 * V4 16-bit length extension, and XOR checksum verification.
 */
class GaiaStreamParser {
    private val buffer = ArrayList<Byte>(256)

    fun reset() {
        buffer.clear()
    }

    fun feed(chunk: ByteArray): List<GaiaPacket> {
        for (b in chunk) buffer.add(b)
        val packets = mutableListOf<GaiaPacket>()

        while (true) {
            // Resync to SOF (0xFF)
            val sofIdx = buffer.indexOfFirst { (it.toInt() and 0xFF) == GaiaConstants.SOF }
            if (sofIdx < 0) {
                buffer.clear()
                break
            }
            if (sofIdx > 0) {
                buffer.subList(0, sofIdx).clear()
            }
            if (buffer.size < 4) break

            val version = buffer[1].toInt() and 0xFF
            val flags = buffer[2].toInt() and 0xFF
            val hasChecksum = (flags and GaiaConstants.FLAG_CHECKSUM) != 0
            val is16BitLen = version >= 4 && (flags and GaiaConstants.FLAG_LENGTH_16BIT) != 0

            val headerSize = if (is16BitLen) 9 else 8
            if (buffer.size < headerSize) break

            val payloadLen = if (is16BitLen) {
                ((buffer[3].toInt() and 0xFF) shl 8) or (buffer[4].toInt() and 0xFF)
            } else {
                buffer[3].toInt() and 0xFF
            }
            val totalLen = headerSize + payloadLen + if (hasChecksum) 1 else 0
            if (buffer.size < totalLen) break

            if (hasChecksum) {
                var xor = 0
                for (i in 0 until totalLen - 1) {
                    xor = xor xor (buffer[i].toInt() and 0xFF)
                }
                val expected = buffer[totalLen - 1].toInt() and 0xFF
                if (xor != expected) {
                    // Bad checksum: drop SOF and resync
                    buffer.removeAt(0)
                    continue
                }
            }

            val vendorOffset = if (is16BitLen) 5 else 4
            val vendorId = ((buffer[vendorOffset].toInt() and 0xFF) shl 8) or
                (buffer[vendorOffset + 1].toInt() and 0xFF)
            val commandId = ((buffer[vendorOffset + 2].toInt() and 0xFF) shl 8) or
                (buffer[vendorOffset + 3].toInt() and 0xFF)

            val payload = ByteArray(payloadLen) { i -> buffer[headerSize + i] }
            buffer.subList(0, totalLen).clear()

            packets.add(
                GaiaPacket(
                    vendorId = vendorId,
                    commandId = commandId,
                    payload = payload,
                    version = version,
                    useChecksum = hasChecksum,
                )
            )
        }
        return packets
    }
}

fun ByteArray.toHexString(): String =
    joinToString(" ") { b ->
        val v = b.toInt() and 0xFF
        val hi = "0123456789ABCDEF"[v ushr 4]
        val lo = "0123456789ABCDEF"[v and 0x0F]
        "$hi$lo"
    }
