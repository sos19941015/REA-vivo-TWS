package com.vivotws.companion.bluetooth

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.Context
import com.vivotws.protocol.TwsTransport
import com.vivotws.protocol.VivoUuids
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.util.UUID

data class PairedBtDevice(
    val name: String,
    val address: String,
    val isVivoTws: Boolean,
    val isSystemConnected: Boolean,
    val matchedModelName: String? = null,
)

@SuppressLint("MissingPermission")
class AndroidBluetoothScanner(private val context: Context) {
    val adapter: BluetoothAdapter?
        get() = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    fun getPairedDevices(modelNameMatcher: (String) -> String?): List<PairedBtDevice> {
        val bonded = adapter?.bondedDevices ?: return emptyList()
        return bonded.map { dev ->
            val name = dev.name ?: dev.address
            val uuids = dev.uuids?.map { it.uuid.toString() }.orEmpty()
            val hasVivoUuid = uuids.any { VivoUuids.isVivoUuid(it) }
            val matched = modelNameMatcher(name)
            val isVivo = hasVivoUuid || matched != null ||
                name.contains("vivo", ignoreCase = true) ||
                name.contains("iqoo", ignoreCase = true)
            val sysConn = isDeviceConnected(dev)
            PairedBtDevice(
                name = name,
                address = dev.address,
                isVivoTws = isVivo,
                isSystemConnected = sysConn,
                matchedModelName = matched,
            )
        }.sortedWith(
            compareByDescending<PairedBtDevice> { it.isVivoTws && it.isSystemConnected }
                .thenByDescending { it.isVivoTws }
                .thenByDescending { it.isSystemConnected }
        )
    }

    fun getRemoteDevice(address: String): BluetoothDevice? =
        runCatching { adapter?.getRemoteDevice(address) }.getOrNull()

    private fun isDeviceConnected(device: BluetoothDevice): Boolean =
        runCatching {
            val m = device.javaClass.getMethod("isConnected")
            (m.invoke(device) as? Boolean) == true
        }.getOrDefault(false)
}

@SuppressLint("MissingPermission")
class AndroidRfcommTransport(
    private val adapter: BluetoothAdapter?,
    private val device: BluetoothDevice,
    private val scope: CoroutineScope,
    private val forcedChannel: Int? = null,
) : TwsTransport {

    private var socket: BluetoothSocket? = null
    private var readJob: Job? = null

    private val _incoming = MutableSharedFlow<ByteArray>(
        replay = 0,
        extraBufferCapacity = 64,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    override val incomingChunks: Flow<ByteArray> = _incoming.asSharedFlow()

    override val deviceName: String get() = device.name ?: device.address
    override val deviceAddress: String get() = device.address
    override val isConnected: Boolean get() = socket?.isConnected == true

    override suspend fun connect() = withContext(Dispatchers.IO) {
        // Cancel discovery first so socket.connect() does not block or time out
        runCatching { adapter?.cancelDiscovery() }

        var lastError: Throwable? = null
        var connectedSocket: BluetoothSocket? = null

        if (forcedChannel != null && forcedChannel > 0) {
            connectedSocket = connectByChannel(forcedChannel, insecure = true)
                ?: connectByChannel(forcedChannel, insecure = false)
        } else {
            // Merge advertised vivo SDP UUIDs with known GAIA priority UUIDs
            val advertisedVivoUuids = device.uuids
                ?.map { it.uuid.toString() }
                ?.filter { VivoUuids.isVivoUuid(it) }
                .orEmpty()
            val candidateUuids = (VivoUuids.RFCOMM_PRIORITY + advertisedVivoUuids).distinct()

            outer@ for (uuidStr in candidateUuids) {
                val uuid = runCatching { UUID.fromString(uuidStr) }.getOrNull() ?: continue
                for (insecure in listOf(true, false)) {
                    try {
                        val s = if (insecure) {
                            device.createInsecureRfcommSocketToServiceRecord(uuid)
                        } else {
                            device.createRfcommSocketToServiceRecord(uuid)
                        }
                        s.connect()
                        connectedSocket = s
                        break@outer
                    } catch (e: Throwable) {
                        lastError = e
                    }
                }
            }

            if (connectedSocket == null) {
                outerCh@ for (ch in 1..5) {
                    for (insecure in listOf(true, false)) {
                        val s = connectByChannel(ch, insecure) { e -> lastError = e }
                        if (s != null) {
                            connectedSocket = s
                            break@outerCh
                        }
                    }
                }
            }
        }

        val active = connectedSocket ?: throw IOException(
            "無法連上耳機控制通道（請確認耳機已開蓋連上藍牙；若為 vivo 手機，系統內建耳機服務可能正在佔用連線）",
            lastError,
        )
        socket = active

        readJob = scope.launch(Dispatchers.IO) {
            val buf = ByteArray(1024)
            val input = active.inputStream
            while (isActive && active.isConnected) {
                val n = try {
                    input.read(buf)
                } catch (_: IOException) {
                    break
                }
                if (n <= 0) break
                _incoming.emit(buf.copyOf(n))
            }
        }
    }

    private fun connectByChannel(
        channel: Int,
        insecure: Boolean,
        onError: (Throwable) -> Unit = {},
    ): BluetoothSocket? {
        val methodName = if (insecure) "createInsecureRfcommSocket" else "createRfcommSocket"
        var s: BluetoothSocket? = null
        return try {
            val m = device.javaClass.getMethod(methodName, Int::class.javaPrimitiveType)
            s = m.invoke(device, channel) as BluetoothSocket
            s.connect()
            s
        } catch (e: Throwable) {
            runCatching { s?.close() }
            onError(e)
            null
        }
    }

    override suspend fun disconnect() = withContext(Dispatchers.IO) {
        readJob?.cancel()
        readJob = null
        runCatching { socket?.close() }
        socket = null
    }

    override suspend fun send(data: ByteArray) = withContext(Dispatchers.IO) {
        val s = socket ?: throw IOException("耳機尚未連線")
        s.outputStream.write(data)
        s.outputStream.flush()
    }
}
