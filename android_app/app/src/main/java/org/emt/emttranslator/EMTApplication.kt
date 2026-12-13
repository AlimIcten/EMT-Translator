package org.emt.emttranslator

import android.app.Application
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File

class EMTApplication : Application() {
    lateinit var dataRoot: File
        private set
    lateinit var seedRoot: File
        private set

    override fun onCreate() {
        super.onCreate()
        dataRoot = File(filesDir, "emt-data").apply { mkdirs() }
        seedRoot = File(cacheDir, "emt-seed").apply { mkdirs() }
        extractSeedAssetsIfNeeded()
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
    }

    /** Synchronously read cached UI preferences (theme, reader theme, hasApiKeys) before first frame. */
    fun readCachedThemeId(): String {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        val cached = prefs.getString(KEY_UI_THEME, null)
        if (!cached.isNullOrBlank()) return cached
        // One-time migration fallback for upgrades from v1.4.2/v2.0.x before SharedPreferences existed
        val settingsFile = File(dataRoot, "user_settings.json")
        if (settingsFile.isFile) {
            try {
                val obj = JSONObject(settingsFile.readText())
                val theme = obj.optString("ui_theme", "emilia").ifBlank { "emilia" }
                prefs.edit().putString(KEY_UI_THEME, theme).apply()
                return theme
            } catch (_: Exception) {
            }
        }
        return "emilia"
    }

    fun readCachedReaderThemeId(): String {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        return prefs.getString(KEY_UI_READER_THEME, "same") ?: "same"
    }

    fun readCachedHasApiKeys(): Boolean {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        if (prefs.contains(KEY_HAS_API_KEYS)) {
            return prefs.getBoolean(KEY_HAS_API_KEYS, false)
        }
        // Check existence of encrypted keystore file without reading secrets
        return File(dataRoot, "gemini_api_key.enc").isFile
    }

    fun cacheUiPrefs(themeId: String? = null, readerThemeId: String? = null, hasApiKeys: Boolean? = null) {
        val editor = getSharedPreferences(PREFS_NAME, MODE_PRIVATE).edit()
        if (themeId != null) editor.putString(KEY_UI_THEME, themeId)
        if (readerThemeId != null) editor.putString(KEY_UI_READER_THEME, readerThemeId)
        if (hasApiKeys != null) editor.putBoolean(KEY_HAS_API_KEYS, hasApiKeys)
        editor.apply()
    }

    private fun extractSeedAssetsIfNeeded() {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        val lastVer = prefs.getString(KEY_SEED_VERSION, "")
        val glossarySeed = File(seedRoot, "glossary.json")
        if (lastVer == BuildConfig.VERSION_NAME && glossarySeed.isFile) {
            return
        }
        val seedFiles = try {
            assets.list("emt_seed") ?: emptyArray()
        } catch (_: Exception) {
            emptyArray()
        }
        for (name in seedFiles) {
            val outFile = File(seedRoot, name)
            try {
                assets.open("emt_seed/$name").use { input ->
                    outFile.outputStream().use { output ->
                        input.copyTo(output)
                    }
                }
            } catch (_: Exception) {
            }
        }
        prefs.edit().putString(KEY_SEED_VERSION, BuildConfig.VERSION_NAME).apply()
    }

    companion object {
        private const val PREFS_NAME = "emt_ui_prefs"
        private const val KEY_UI_THEME = "ui_theme"
        private const val KEY_UI_READER_THEME = "ui_reader_theme"
        private const val KEY_HAS_API_KEYS = "has_api_keys"
        private const val KEY_SEED_VERSION = "seed_version"
    }
}
