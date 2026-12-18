package com.vivotws.companion.bluetooth

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothCodecConfig
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.os.Build
import android.util.Log
import com.vivotws.protocol.OsAudioEndpointInfo

/**
 * Inspects Android Bluetooth A2DP / LE Audio (LC3) active codec and output format.
 * Supports Android 15+ extendedCodecType (BluetoothCodecType), legacy codecType,
 * LDAC codecSpecific1 bitrate (330/660/990 kbps), sticky CODEC_CONFIG_CHANGED broadcast,
 * and AudioManager.getDevices() format fallback.
 */
@SuppressLint("MissingPermission")
class AndroidAudioInspector(private val context: Context) {
    private val adapter: BluetoothAdapter?
        get() = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    fun queryActiveAudio(targetMac: String? = null, onResult: (OsAudioEndpointInfo?) -> Unit) {
        val audioFallback = queryAudioManagerFallback()

        // 1. Check sticky A2DP CODEC_CONFIG_CHANGED broadcast if available
        val stickyCodec = readStickyCodecBroadcast(targetMac, audioFallback)
        if (stickyCodec != null) {
            onResult(stickyCodec)
        } else if (audioFallback != null) {
            onResult(audioFallback)
        }

        val bt = adapter ?: return

        // 2. Query BluetoothA2dp proxy directly
        runCatching {
            bt.getProfileProxy(context, object : BluetoothProfile.ServiceListener {
                override fun onServiceConnected(profile: Int, proxy: BluetoothProfile) {
                    val match: BluetoothDevice? = runCatching {
                        proxy.connectedDevices.firstOrNull {
                            targetMac == null || it.address.equals(targetMac, true)
                        }
                    }.getOrNull()
                    if (match != null) {
                        val info = readA2dpCodecInfo(proxy, match, audioFallback)
                        onResult(info)
                    }
                    runCatching { bt.closeProfileProxy(profile, proxy) }
                }

                override fun onServiceDisconnected(profile: Int) {}
            }, BluetoothProfile.A2DP)
        }

        // 3. Query LE Audio (LC3) in parallel on Android 13+
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            runCatching {
                bt.getProfileProxy(context, object : BluetoothProfile.ServiceListener {
                    override fun onServiceConnected(profile: Int, proxy: BluetoothProfile) {
                        val match = runCatching {
                            proxy.connectedDevices.firstOrNull {
                                targetMac == null || it.address.equals(targetMac, true)
                            }
                        }.getOrNull()
                        if (match != null) {
                            onResult(
                                OsAudioEndpointInfo(
                                    mac = match.address,
                                    codecName = "LC3 (LE Audio)",
                                    btBitrate = "160–320 kbps",
                                    sampleRateHz = audioFallback?.sampleRateHz?.takeIf { it > 0 } ?: 48000,
                                    bitDepth = audioFallback?.bitDepth?.takeIf { it > 0 } ?: 16,
                                    channels = 2,
                                    isLeAudio = true,
                                    sourceLabel = "Android LE Audio 偵測",
                                )
                            )
                        }
                        runCatching { bt.closeProfileProxy(profile, proxy) }
                    }

                    override fun onServiceDisconnected(profile: Int) {}
                }, BluetoothProfile.LE_AUDIO)
            }
        }
    }

    private fun readStickyCodecBroadcast(
        targetMac: String?,
        audioFallback: OsAudioEndpointInfo?,
    ): OsAudioEndpointInfo? {
        return runCatching {
            val filter = IntentFilter("android.bluetooth.a2dp.profile.action.CODEC_CONFIG_CHANGED")
            val intent: Intent = context.registerReceiver(null, filter) ?: return null
            val dev = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE)
            }
            if (targetMac != null && dev != null && !dev.address.equals(targetMac, true)) {
                return null
            }
            val status = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra("android.bluetooth.extra.CODEC_STATUS", Any::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra("android.bluetooth.extra.CODEC_STATUS")
            } ?: return null
            val cfg = status.javaClass.getMethod("getCodecConfig").invoke(status) as? BluetoothCodecConfig
                ?: return null
            decodeCodecConfig(cfg, dev?.address ?: targetMac.orEmpty(), audioFallback, "Android A2DP 廣播")
        }.getOrNull()
    }

    private fun readA2dpCodecInfo(
        proxy: BluetoothProfile,
        device: BluetoothDevice,
        audioFallback: OsAudioEndpointInfo?,
    ): OsAudioEndpointInfo {
        val codecCfg = runCatching {
            val statusMethod = proxy.javaClass.getMethod("getCodecStatus", BluetoothDevice::class.java)
            val status = statusMethod.invoke(proxy, device)
            val cfgMethod = status?.javaClass?.getMethod("getCodecConfig")
            cfgMethod?.invoke(status) as? BluetoothCodecConfig
        }.onFailure { e ->
            Log.e(TAG, "getCodecStatus failed: ${e.javaClass.simpleName}: ${e.message}")
        }.getOrNull()

        if (codecCfg == null) {
            return audioFallback?.copy(mac = device.address) ?: OsAudioEndpointInfo(
                mac = device.address,
                codecName = "A2DP (已連線)",
                btBitrate = "--",
                sampleRateHz = 48000,
                bitDepth = 16,
                channels = 2,
                sourceLabel = "Android A2DP",
            )
        }

        return decodeCodecConfig(codecCfg, device.address, audioFallback, "Android A2DP 偵測")
    }

    @Suppress("DEPRECATION")
    private fun decodeCodecConfig(
        codecCfg: BluetoothCodecConfig,
        mac: String,
        audioFallback: OsAudioEndpointInfo?,
        sourceLabel: String,
    ): OsAudioEndpointInfo {
        // Android 15+ (API 35) provides BluetoothCodecType via getExtendedCodecType()
        val extCodecName = if (Build.VERSION.SDK_INT >= 35) {
            runCatching {
                val ext = codecCfg.javaClass.getMethod("getExtendedCodecType").invoke(codecCfg)
                ext?.javaClass?.getMethod("getCodecName")?.invoke(ext) as? String
            }.getOrNull()
        } else null

        val rawType = codecCfg.codecType
        val spec1 = codecCfg.codecSpecific1

        val (codecName, bitrate) = when {
            !extCodecName.isNullOrBlank() -> {
                val normalized = when {
                    extCodecName.contains("LDAC", ignoreCase = true) -> "LDAC"
                    extCodecName.contains("APTX_ADAPTIVE", ignoreCase = true) ||
                        extCodecName.contains("aptX Adaptive", ignoreCase = true) -> "aptX Adaptive"
                    extCodecName.contains("APTX_HD", ignoreCase = true) -> "aptX HD"
                    extCodecName.contains("APTX_LOSSLESS", ignoreCase = true) -> "aptX Lossless"
                    extCodecName.contains("APTX", ignoreCase = true) -> "aptX"
                    extCodecName.contains("AAC", ignoreCase = true) -> "AAC"
                    extCodecName.contains("SBC", ignoreCase = true) -> "SBC"
                    else -> extCodecName
                }
                normalized to bitrateForCodec(normalized, spec1)
            }
            rawType == BluetoothCodecConfig.SOURCE_CODEC_TYPE_LDAC -> "LDAC" to ldacBitrate(spec1)
            rawType == BluetoothCodecConfig.SOURCE_CODEC_TYPE_AAC -> "AAC" to "~256 kbps"
            rawType == BluetoothCodecConfig.SOURCE_CODEC_TYPE_SBC -> "SBC" to "~328 kbps"
            rawType == BluetoothCodecConfig.SOURCE_CODEC_TYPE_APTX -> "aptX" to "~352 kbps"
            rawType == BluetoothCodecConfig.SOURCE_CODEC_TYPE_APTX_HD -> "aptX HD" to "~576 kbps"
            rawType == 6 || rawType == 7 -> "aptX Adaptive" to "279–860 kbps"
            else -> "A2DP" to "--"
        }

        val sr = when (codecCfg.sampleRate) {
            BluetoothCodecConfig.SAMPLE_RATE_44100 -> 44100
            BluetoothCodecConfig.SAMPLE_RATE_48000 -> 48000
            BluetoothCodecConfig.SAMPLE_RATE_88200 -> 88200
            BluetoothCodecConfig.SAMPLE_RATE_96000 -> 96000
            BluetoothCodecConfig.SAMPLE_RATE_176400 -> 176400
            BluetoothCodecConfig.SAMPLE_RATE_192000 -> 192000
            else -> audioFallback?.sampleRateHz?.takeIf { it > 0 } ?: 48000
        }
        val bits = when (codecCfg.bitsPerSample) {
            BluetoothCodecConfig.BITS_PER_SAMPLE_16 -> 16
            BluetoothCodecConfig.BITS_PER_SAMPLE_24 -> 24
            BluetoothCodecConfig.BITS_PER_SAMPLE_32 -> 32
            else -> audioFallback?.bitDepth?.takeIf { it > 0 } ?: 16
        }

        return OsAudioEndpointInfo(
            mac = mac,
            codecName = codecName,
            btBitrate = bitrate,
            sampleRateHz = sr,
            bitDepth = bits,
            channels = 2,
            isLeAudio = false,
            sourceLabel = sourceLabel,
        )
    }

    private fun bitrateForCodec(name: String, spec1: Long): String = when {
        name.contains("LDAC", ignoreCase = true) -> ldacBitrate(spec1)
        name.contains("AAC", ignoreCase = true) -> "~256 kbps"
        name.contains("SBC", ignoreCase = true) -> "~328 kbps"
        name.contains("aptX Lossless", ignoreCase = true) -> "最高 1200 kbps"
        name.contains("aptX Adaptive", ignoreCase = true) -> "279–860 kbps"
        name.contains("aptX HD", ignoreCase = true) -> "~576 kbps"
        name.contains("aptX", ignoreCase = true) -> "~352 kbps"
        else -> "--"
    }

    private fun ldacBitrate(spec1: Long): String = when (spec1.toInt()) {
        1000 -> "990 kbps (音質優先)"
        1001 -> "660 kbps (標準平衡)"
        1002 -> "330 kbps (連線優先)"
        else -> "330–990 kbps (自適應)"
    }

    private fun queryAudioManagerFallback(): OsAudioEndpointInfo? {
        val am = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager ?: return null
        val outputs = am.getDevices(AudioManager.GET_DEVICES_OUTPUTS)

        val bleDev = outputs.firstOrNull {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                (it.type == AudioDeviceInfo.TYPE_BLE_HEADSET || it.type == AudioDeviceInfo.TYPE_BLE_SPEAKER)
        }
        if (bleDev != null) {
            val sr = bleDev.sampleRates.maxOrNull() ?: 48000
            return OsAudioEndpointInfo(
                mac = bleDev.address ?: "",
                codecName = "LC3 (LE Audio)",
                btBitrate = "160–320 kbps",
                sampleRateHz = sr,
                bitDepth = 16,
                channels = 2,
                isLeAudio = true,
                sourceLabel = "Android 音訊裝置",
            )
        }

        val a2dpDev = outputs.firstOrNull { it.type == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP } ?: return null
        val sr = a2dpDev.sampleRates.maxOrNull() ?: 48000
        val encs = a2dpDev.encodings
        val bits = when {
            encs.contains(AudioFormat.ENCODING_PCM_24BIT_PACKED) -> 24
            encs.contains(AudioFormat.ENCODING_PCM_32BIT) || encs.contains(AudioFormat.ENCODING_PCM_FLOAT) -> 24
            else -> 16
        }
        // Do NOT guess AAC/SBC when only AudioManager is available (could be LDAC 48kHz!)
        return OsAudioEndpointInfo(
            mac = a2dpDev.address ?: "",
            codecName = "A2DP",
            btBitrate = "--",
            sampleRateHz = sr,
            bitDepth = bits,
            channels = a2dpDev.channelCounts.maxOrNull() ?: 2,
            isLeAudio = false,
            sourceLabel = "Android 音訊裝置",
        )
    }

    companion object {
        private const val TAG = "VivoTwsAudio"
    }
}
