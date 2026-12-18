package com.vivotws.companion.bluetooth

import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import com.vivotws.protocol.BleFastPairBroadcast
import com.vivotws.protocol.BleFastPairParser

/**
 * Passive BLE Fast Pair battery broadcast scanner (0x8486 / 0x0837).
 */
@SuppressLint("MissingPermission")
class AndroidBleScanner(private val context: Context) {
    private var callback: ScanCallback? = null

    fun start(
        modelResolver: (Int) -> String,
        onBroadcast: (BleFastPairBroadcast) -> Unit,
    ) {
        stop()
        val scanner = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)
            ?.adapter?.bluetoothLeScanner ?: return

        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val record = result.scanRecord ?: return
                val addr = result.device?.address ?: ""
                val rssi = result.rssi

                // Check Service Data (0x16)
                record.serviceData?.forEach { (parcelUuid, data) ->
                    val uuid16 = ((parcelUuid.uuid.mostSignificantBits shr 32) and 0xFFFF).toInt()
                    val section = byteArrayOf((uuid16 and 0xFF).toByte(), ((uuid16 shr 8) and 0xFF).toByte()) + data
                    BleFastPairParser.parseSection(section, addr, rssi, modelResolver)?.let(onBroadcast)
                }

                // Check Manufacturer Specific Data (0xFF)
                val msd = record.manufacturerSpecificData
                if (msd != null) {
                    for (i in 0 until msd.size()) {
                        val companyId = msd.keyAt(i)
                        val data = msd.valueAt(i) ?: continue
                        val section = byteArrayOf((companyId and 0xFF).toByte(), ((companyId shr 8) and 0xFF).toByte()) + data
                        BleFastPairParser.parseSection(section, addr, rssi, modelResolver)?.let(onBroadcast)
                    }
                }
            }
        }
        callback = cb
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        scanner.startScan(null, settings, cb)
    }

    fun stop() {
        val cb = callback ?: return
        callback = null
        val scanner = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)
            ?.adapter?.bluetoothLeScanner
        runCatching { scanner?.stopScan(cb) }
    }
}
