package com.vivotws.protocol

import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

@OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
class ProtocolTest {

    @Test
    fun handshakeFrameMatchesExactBytes() {
        val pkt = GaiaPacket(GaiaConstants.VENDOR_QUALCOMM, GaiaConstants.CMD_GET_API_VERSION)
        assertEquals("FF 01 00 00 00 0A 03 00", pkt.toHex())
    }

    @Test
    fun v4LengthExtensionAutoUpgradesAndRoundTrips() {
        val largePayload = ByteArray(300) { (it and 0xFF).toByte() }
        val pkt = GaiaPacket(
            vendorId = GaiaConstants.VENDOR_VIVO,
            commandId = 0x0133,
            payload = largePayload,
            version = 1,
            useChecksum = true,
        )
        val encoded = pkt.encode()
        assertEquals(4, encoded[1].toInt() and 0xFF) // Auto-upgraded to V4
        val parsed = GaiaStreamParser().feed(encoded)
        assertEquals(1, parsed.size)
        assertEquals(300, parsed[0].payload.size)
        assertTrue(largePayload.contentEquals(parsed[0].payload))
    }

    @Test
    fun streamParserHandlesFragmentationBadChecksumAndResync() {
        val good = GaiaPacket(
            vendorId = GaiaConstants.VENDOR_VIVO,
            commandId = VivoCommand.SET_AUDIO_EFFECT.opcode,
            payload = byteArrayOf(AudioEffect.MONSTER_SOUND.code.toByte()),
            useChecksum = true,
        )
        val corrupted = good.encode().also { it[it.lastIndex] = (it.last().toInt() xor 0x55).toByte() }
        val stream = byteArrayOf(0x12, 0x34) + corrupted + good.encode()

        val parser = GaiaStreamParser()
        val out = mutableListOf<GaiaPacket>()
        for (b in stream) {
            out += parser.feed(byteArrayOf(b))
        }
        assertEquals(1, out.size)
        assertEquals(VivoCommand.SET_AUDIO_EFFECT.opcode, out[0].commandId)
        assertEquals(AudioEffect.MONSTER_SOUND.code, out[0].payload[0].toInt() and 0xFF)
    }

    @Test
    fun audioCodecMaskAndLeAudioSummary() {
        val supported = AudioCodecCatalog.parseSupportedMask(0x0E)
        assertEquals(listOf("SBC", "AAC", "LDAC", "aptX Adaptive / Lossless"), supported)

        val leSummary = buildAudioCodecSummary(
            earbudCurrentCodec = 3,
            earbudCodecConfigMask = 0x0E,
            osAudio = OsAudioEndpointInfo(
                codecName = "LC3 (LE Audio)",
                btBitrate = "160–320 kbps",
                sampleRateHz = 48000,
                bitDepth = 16,
                channels = 2,
                isLeAudio = true,
                sourceLabel = "Android LE Audio",
            ),
        )
        assertTrue(leSummary.isLeAudio)
        assertEquals("LC3 (LE Audio)", leSummary.codecName)
        assertEquals(1536, leSummary.pcmBitrateKbps)
    }

    @Test
    fun bleFastPairParserDecodesBroadcast() {
        val section = ByteArray(20)
        section[0] = 0x86.toByte()
        section[1] = 0x84.toByte()
        section[10] = 0x0A
        section[11] = 80
        section[12] = 95
        section[13] = 90
        section[14] = 0x04
        section[15] = 120 // vivo TWS 4
        val parsed = BleFastPairParser.parseSection(section, "1C:7A:43:7B:D2:8B", -45) { "vivo TWS 4" }
        assertNotNull(parsed)
        assertEquals(120, parsed.modelId)
        assertEquals(90, parsed.leftBattery)
        assertEquals(95, parsed.rightBattery)
        assertEquals(80, parsed.boxBattery)
        assertTrue(parsed.boxCharging)
    }

    @Test
    fun rightDoubleClickBit4MaskAndUnsolicitedPushAndDualDevices() = runTest {
        val incoming = MutableSharedFlow<ByteArray>(extraBufferCapacity = 32, onBufferOverflow = BufferOverflow.DROP_OLDEST)
        val sentPackets = mutableListOf<GaiaPacket>()
        val parser = GaiaStreamParser()

        val customTransport = object : TwsTransport {
            override var isConnected: Boolean = false
            override val deviceName: String = "vivo TWS 4"
            override val deviceAddress: String = "1C:7A:43:7B:D2:8B"
            override val incomingChunks: Flow<ByteArray> = incoming.asSharedFlow()
            override suspend fun connect() { isConnected = true }
            override suspend fun disconnect() { isConnected = false }
            override suspend fun send(data: ByteArray) {
                for (p in parser.feed(data)) {
                    sentPackets += p
                    // Reply with bit 4 (0x10) set on right-ear double-click byte (0x10 = 0x10 | VOICE_ASSISTANT)
                    val respData = when (p.baseCommand) {
                        VivoCommand.GET_DOUBLE_CLICK.opcode -> byteArrayOf(0x02, 0x10)
                        VivoCommand.GET_DUAL_ALL_DEVICES.opcode -> {
                            val n1 = "Phone".encodeToByteArray()
                            val n2 = "PC".encodeToByteArray()
                            byteArrayOf(2) +
                                VivoPayloadCodecs.encodeMac("AA:BB:CC:11:22:33") + byteArrayOf(0, 0, 0, 1, n1.size.toByte()) + n1 +
                                VivoPayloadCodecs.encodeMac("DD:EE:FF:44:55:66") + byteArrayOf(0, 0, 0, 1, n2.size.toByte()) + n2
                        }
                        else -> ByteArray(0)
                    }
                    incoming.emit(GaiaPacket.ack(p.vendorId, p.baseCommand, GaiaAckStatus.SUCCESS, respData).encode())
                }
            }
        }

        val client = VivoTwsClient(backgroundScope)
        client.connect(customTransport, localHostMac = "AA:BB:CC:11:22:33")

        // Verify bit 4 (0x10) on right ear was stripped properly
        assertEquals(DoubleClickAction.PREV_TRACK, client.state.value.doubleClickLeft)
        assertEquals(DoubleClickAction.VOICE_ASSISTANT, client.state.value.doubleClickRight)

        // Verify unsolicited push packet (NO ACK flag!) updates battery & wear-both warning
        val pushBat = GaiaPacket(GaiaConstants.VENDOR_VIVO, VivoCommand.GET_BATTERY.opcode, byteArrayOf(55, 60, 70, 0x01))
        incoming.emit(pushBat.encode())
        runCurrent()
        yield()
        assertEquals(55, client.state.value.battery.left, "logs=${client.logs.value.takeLast(5)}")
        assertTrue(client.state.value.battery.leftCharging)

        val pushWearErr = GaiaPacket(GaiaConstants.VENDOR_VIVO, VivoCommand.GET_NOISE_CONTROL.opcode, byteArrayOf(3, 0))
        incoming.emit(pushWearErr.encode())
        runCurrent()
        yield()
        assertTrue(client.state.value.noiseWearBothWarning)

        // Verify 0x014A places host MAC first with flag=1 followed by target MAC
        sentPackets.clear()
        client.setDualDeviceConnection("DD:EE:FF:44:55:66", connect = false)
        val setDualPkt = sentPackets.first { it.baseCommand == VivoCommand.SET_DUAL_DEVICES_STATE.opcode }
        assertEquals(14, setDualPkt.payload.size)
        assertEquals("AA:BB:CC:11:22:33", VivoPayloadCodecs.formatMac(setDualPkt.payload.copyOfRange(0, 6)))
        assertEquals(1, setDualPkt.payload[6].toInt())
        assertEquals("DD:EE:FF:44:55:66", VivoPayloadCodecs.formatMac(setDualPkt.payload.copyOfRange(7, 13)))
        assertEquals(0, setDualPkt.payload[13].toInt())

        // Verify unsolicited 0x024B REPORT_DUAL_CONNECT_RESULT
        val pushDual = GaiaPacket(
            GaiaConstants.VENDOR_VIVO,
            VivoCommand.REPORT_DUAL_CONNECT_RESULT.opcode,
            VivoPayloadCodecs.encodeMac("DD:EE:FF:44:55:66") + byteArrayOf(0),
        )
        incoming.emit(pushDual.encode())
        runCurrent()
        yield()
        assertFalse(client.state.value.dualDevices.first { it.mac == "DD:EE:FF:44:55:66" }.connected)

        // Verify empty-ackData SET responses (real physical earbud firmware behavior!) update UI state immediately
        client.setAudioEffect(AudioEffect.MONSTER_SOUND)
        assertEquals(AudioEffect.MONSTER_SOUND, client.state.value.audioEffect)
        client.setLowLatencyGaming(true)
        assertTrue(client.state.value.lowLatencyGaming)
        client.setDoubleClick(isRight = true, action = DoubleClickAction.PLAY_PAUSE)
        assertEquals(DoubleClickAction.PLAY_PAUSE, client.state.value.doubleClickRight)

        client.disconnect()
    }

    @Test
    fun clientSyncAndMonsterSoundEndToEnd() = runTest {
        val client = VivoTwsClient(backgroundScope)
        client.connect(MockTwsTransport(modelId = 120))

        val s1 = client.state.value
        assertTrue(s1.connected)
        assertEquals("proto=3 API=2.1", s1.apiVersion)
        assertEquals(88, s1.battery.left)
        assertEquals(AudioEffect.MONSTER_SOUND, s1.audioEffect)
        assertEquals("LDAC", s1.audioCodecSummary.codecName)
        assertEquals(listOf("SBC", "AAC", "LDAC", "aptX Adaptive / Lossless"), s1.audioCodecSummary.supportedCodecs)

        client.setAudioEffect(AudioEffect.MEGA_BASS)
        assertEquals(AudioEffect.MEGA_BASS, client.state.value.audioEffect)
        client.setAudioEffect(AudioEffect.MONSTER_SOUND)
        assertEquals(AudioEffect.MONSTER_SOUND, client.state.value.audioEffect)

        client.disconnect()
    }
}
