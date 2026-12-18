plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.multiplatform) apply false
    alias(libs.plugins.kotlin.compose) apply false
    alias(libs.plugins.kotlin.serialization) apply false
}

// Workaround for Windows JDK 21 @argfile ANSI codepage mismatch when project lives under CJK paths (e.g. "桌面")
if (rootDir.absolutePath.any { it.code >= 128 }) {
    val asciiBuildRoot = File(System.getProperty("java.io.tmpdir"), "vivo-tws-kotlin-build")
    allprojects {
        layout.buildDirectory.set(File(asciiBuildRoot, project.name))
    }
}
