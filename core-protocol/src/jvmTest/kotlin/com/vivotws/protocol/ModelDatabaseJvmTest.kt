package com.vivotws.protocol

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class ModelDatabaseJvmTest {

    @Test
    fun loadsAll51VivoAndIqooTwsModelsFromRealJson() {
        val rootProp = System.getProperty("vivoTwsRootDir")
        val candidates = buildList {
            if (!rootProp.isNullOrBlank()) {
                add(File(rootProp, "androidApp/src/main/assets/tws_config.json"))
            }
            add(File("../androidApp/src/main/assets/tws_config.json"))
            add(File("androidApp/src/main/assets/tws_config.json"))
        }
        val jsonFile = candidates.firstOrNull { it.exists() }
        assertNotNull(jsonFile, "tws_config.json should exist in androidApp/src/main/assets")

        val db = TwsModelDatabase.fromJson(jsonFile.readText(Charsets.UTF_8))
        assertEquals(51, db.size)

        val tws4 = db.getById(120)
        assertNotNull(tws4)
        assertEquals("vivo TWS 4", tws4.name)
        assertTrue(tws4.supportsAnc)
        assertTrue(tws4.supportsTransparentEffect)
        assertTrue(tws4.supportsLowLatency)

        val matched = db.matchByName("vivo TWS 4 Hi-Fi")
        assertNotNull(matched)
        assertEquals("vivo TWS 4 Hi-Fi", matched.name)
    }
}
