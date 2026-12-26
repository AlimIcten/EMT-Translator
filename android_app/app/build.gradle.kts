import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

val emtAbiProp: String? = project.findProperty("emtAbi") as String?
val targetAbis: List<String> = if (!emtAbiProp.isNullOrBlank()) {
    emtAbiProp.split(",").map { it.trim() }.filter { it.isNotEmpty() }
} else {
    listOf("arm64-v8a", "x86_64")
}

val repoRoot: File = rootProject.file("..")
val stagedPythonDir: File = layout.projectDirectory.dir("src/main/python").asFile
val stagedAssetsDir: File = layout.projectDirectory.dir("src/main/assets/emt_seed").asFile

val syncPythonBackend by tasks.registering(Sync::class) {
    from(File(repoRoot, "src")) {
        into("src")
        exclude("**/__pycache__/**")
        exclude("**/*.pyc")
        exclude("ui/**")
    }
    into(stagedPythonDir)
}

val syncSeedAssets by tasks.registering(Sync::class) {
    from(repoRoot) {
        include("glossary.json", "character_voices.json")
    }
    into(stagedAssetsDir)
}

android {
    namespace = "org.emt.emttranslator"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.emt.emttranslator"
        minSdk = 26
        targetSdk = 35
        versionCode = 102650600
        versionName = "2.6.0"

        ndk {
            abiFilters.clear()
            abiFilters.addAll(targetAbis)
        }
    }

    val userDebugKeystore = File(System.getProperty("user.home"), ".android/debug.keystore")
    val envKeystorePath = System.getenv("EMT_KEYSTORE_PATH")?.takeIf { it.isNotBlank() }
    val envKeystoreFile = envKeystorePath?.let { File(it) }?.takeIf { it.isFile }
    val hasReleaseSigning = envKeystoreFile != null &&
        !System.getenv("EMT_KEYSTORE_PASSWORD").isNullOrBlank() &&
        !System.getenv("EMT_KEY_ALIAS").isNullOrBlank() &&
        !System.getenv("EMT_KEY_PASSWORD").isNullOrBlank()
    val allowDebugReleaseSigning =
        System.getenv("EMT_ALLOW_DEBUG_RELEASE_SIGNING")?.equals("true", ignoreCase = true) == true ||
            (project.findProperty("emtAllowDebugReleaseSigning") as String?)?.equals("true", ignoreCase = true) == true

    signingConfigs {
        getByName("debug") {
            if (userDebugKeystore.isFile) {
                storeFile = userDebugKeystore
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
        if (hasReleaseSigning) {
            create("release") {
                storeFile = envKeystoreFile
                storePassword = System.getenv("EMT_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("EMT_KEY_ALIAS")
                keyPassword = System.getenv("EMT_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            signingConfig = when {
                hasReleaseSigning -> signingConfigs.getByName("release")
                allowDebugReleaseSigning -> signingConfigs.getByName("debug")
                else -> null
            }
        }
        debug {
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }

    lint {
        abortOnError = true
        warningsAsErrors = false
        checkReleaseBuilds = false
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.10"
        val venvPy = File(repoRoot, ".buildenv/bin/python3.10")
        if (venvPy.isFile) {
            buildPython(venvPy.absolutePath)
        }
        pip {
            install("certifi==2026.11.20")
            install("beautifulsoup4==4.15.0")
            install("soupsieve==2.10")
        }
    }
}

tasks.named("preBuild") {
    dependsOn(syncPythonBackend, syncSeedAssets)
}

tasks.matching { it.name.contains("PythonSources") }.configureEach {
    dependsOn(syncPythonBackend)
}

tasks.matching { it.name.contains("Assets") && it.name.startsWith("merge") }.configureEach {
    dependsOn(syncSeedAssets)
}

tasks.matching { it.name in setOf("assembleRelease", "packageRelease", "bundleRelease") }.configureEach {
    doFirst {
        val envKeystorePath = System.getenv("EMT_KEYSTORE_PATH")?.takeIf { it.isNotBlank() }
        val envKeystoreFile = envKeystorePath?.let { File(it) }?.takeIf { it.isFile }
        val hasSigning = envKeystoreFile != null &&
            !System.getenv("EMT_KEYSTORE_PASSWORD").isNullOrBlank() &&
            !System.getenv("EMT_KEY_ALIAS").isNullOrBlank() &&
            !System.getenv("EMT_KEY_PASSWORD").isNullOrBlank()
        val allowDebug =
            System.getenv("EMT_ALLOW_DEBUG_RELEASE_SIGNING")?.equals("true", ignoreCase = true) == true ||
                (project.findProperty("emtAllowDebugReleaseSigning") as String?)?.equals("true", ignoreCase = true) == true
        if (!hasSigning && !allowDebug) {
            throw GradleException(
                "Release APK signing secrets (EMT_KEYSTORE_PATH, EMT_KEYSTORE_PASSWORD, EMT_KEY_ALIAS, EMT_KEY_PASSWORD) " +
                    "are missing. Refusing to silently sign a release build with a debug keystore. " +
                    "Set -PemtAllowDebugReleaseSigning=true only for local testing.",
            )
        }
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2026.12.00")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.activity:activity-compose:1.10.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.animation:animation")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("io.coil-kt:coil-compose:2.7.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20261213")
}
