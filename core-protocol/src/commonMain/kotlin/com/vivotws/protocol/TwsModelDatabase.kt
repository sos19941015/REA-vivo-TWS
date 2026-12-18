package com.vivotws.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

@Serializable
data class TwsBitmapData(
    @SerialName("file_model") val fileModel: Int = 0,
    val exhibit: String = "",
)

@Serializable
data class TwsModelEntry(
    val model: Int,
    val name: String,
    @SerialName("device_type") val deviceType: Int = 1,
    @SerialName("project_name") val projectName: String = "",
    val feature: Map<String, JsonElement> = emptyMap(),
    @SerialName("bitmap_data") val bitmapData: TwsBitmapData? = null,
) {
    fun featureLevel(key: String, default: Int = 0): Int =
        feature[key]?.jsonPrimitive?.intOrNull ?: default

    val fileModel: Int get() = bitmapData?.fileModel ?: model
    val supportsAnc: Boolean get() = featureLevel("noise_reduction") > 0
    val supportsTransparentEffect: Boolean get() = featureLevel("noise_reduction") in setOf(2, 3, 5)
    val supportsWindNoise: Boolean get() = featureLevel("noise_anti_wind") > 0
    val supportsLowLatency: Boolean get() = featureLevel("low_latency_gaming") > 0
    val supportsWearMonitor: Boolean get() = featureLevel("earphone_monitor") > 0
    val supportsFitTest: Boolean get() = featureLevel("earphone_fit_test") > 0
    val findEarphoneV1: Boolean get() = featureLevel("find_earphone") == 1
}

@Serializable
private data class TwsConfigRoot(
    @SerialName("tws_config") val twsConfig: List<TwsModelEntry> = emptyList(),
)

class TwsModelDatabase(entries: List<TwsModelEntry> = emptyList()) {
    private val byId: Map<Int, TwsModelEntry> = entries.associateBy { it.model }
    private val byNameLower: Map<String, TwsModelEntry> = buildMap {
        for (e in entries) {
            put(e.name.lowercase(), e)
            if (e.projectName.isNotEmpty()) put(e.projectName.lowercase(), e)
        }
    }

    val allModels: List<TwsModelEntry> = entries.sortedBy { it.model }
    val size: Int get() = byId.size

    fun getById(modelId: Int): TwsModelEntry? = byId[modelId]

    fun matchByName(btName: String): TwsModelEntry? {
        val low = btName.trim().lowercase()
        if (low.isEmpty()) return null
        byNameLower[low]?.let { return it }
        return byNameLower.entries
            .filter { it.key.length >= 4 && (it.key in low || low in it.key) }
            .maxByOrNull { it.key.length }
            ?.value
    }

    companion object {
        private val json = Json { ignoreUnknownKeys = true }

        fun fromJson(rawJson: String): TwsModelDatabase {
            val root = json.decodeFromString(TwsConfigRoot.serializer(), rawJson)
            return TwsModelDatabase(root.twsConfig)
        }
    }
}
