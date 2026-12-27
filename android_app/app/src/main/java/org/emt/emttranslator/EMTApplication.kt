package org.emt.emttranslator

import android.app.Application
import android.os.Build
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.disk.DiskCache
import coil.memory.MemoryCache
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.emt.emttranslator.state.ResumeInfo
import org.json.JSONObject
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

class EMTApplication : Application(), ImageLoaderFactory {
    lateinit var dataRoot: File
        private set
    lateinit var seedRoot: File
        private set

    private val initLock = Any()
    @Volatile
    private var runtimeReady = false

    override fun onCreate() {
        super.onCreate()
        // Keep Application.onCreate() ultra-light (< 10 ms): no Python.start() or asset copying on Main Thread!
        dataRoot = File(filesDir, "emt-data").apply { mkdirs() }
        seedRoot = File(cacheDir, "emt-seed").apply { mkdirs() }
        installCrashHandler()
    }

    private fun installCrashHandler() {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            try {
                val logsDir = File(dataRoot, "logs").apply { mkdirs() }
                val crashFile = File(logsDir, "crash_last.txt")
                val tmp = File(logsDir, ".crash_last.tmp")
                val sw = StringWriter()
                throwable.printStackTrace(PrintWriter(sw))
                val fmt = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
                    timeZone = TimeZone.getTimeZone("UTC")
                }
                val report = buildString {
                    appendLine("Timestamp (UTC): ${fmt.format(Date())}")
                    appendLine("App Version: ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
                    appendLine("Android: SDK ${Build.VERSION.SDK_INT} (${Build.VERSION.RELEASE})")
                    appendLine("Device: ${Build.MANUFACTURER} ${Build.MODEL}")
                    appendLine("ABIs: ${Build.SUPPORTED_ABIS.joinToString(", ")}")
                    appendLine("Thread: ${thread.name}")
                    appendLine()
                    append(sw.toString())
                }
                tmp.writeText(report, Charsets.UTF_8)
                tmp.renameTo(crashFile)
            } catch (_: Throwable) {
            } finally {
                previous?.uncaughtException(thread, throwable)
            }
        }
    }

    /** Called lazily on Dispatchers.IO inside PythonBridge.ensureBridge() so first frame never blocks. */
    fun ensurePythonAndSeedsStarted() {
        if (runtimeReady) return
        synchronized(initLock) {
            if (runtimeReady) return
            extractSeedAssetsIfNeeded()
            if (!Python.isStarted()) {
                repairCorruptChaquopyCacheIfNeeded()
                Python.start(AndroidPlatform(this))
            }
            runtimeReady = true
        }
    }

    private fun repairCorruptChaquopyCacheIfNeeded() {
        val chaquopyDir = File(filesDir, "chaquopy")
        if (!chaquopyDir.isDirectory) return
        val roots = listOf(
            File(chaquopyDir, "bootstrap-native"),
            File(chaquopyDir, "AssetFinder"),
        )
        val hasEmptySharedLib = roots.any { root ->
            root.isDirectory && root.walkTopDown().any { it.isFile && it.name.endsWith(".so") && it.length() == 0L }
        }
        if (hasEmptySharedLib) {
            chaquopyDir.deleteRecursively()
            getSharedPreferences("chaquopy", MODE_PRIVATE).edit().clear().commit()
        }
    }

    override fun newImageLoader(): ImageLoader {
        return ImageLoader.Builder(this)
            .memoryCache {
                MemoryCache.Builder(this)
                    .maxSizePercent(0.25)
                    .build()
            }
            .diskCache {
                DiskCache.Builder()
                    .directory(File(cacheDir, "coil_image_cache"))
                    .maxSizeBytes(80L * 1024L * 1024L)
                    .build()
            }
            .crossfade(false)
            .respectCacheHeaders(false)
            .build()
    }

    /** Synchronously read cached UI preferences (theme, reader theme, hasApiKeys, resume) before first frame. */
    fun readCachedThemeId(): String {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        val cached = prefs.getString(KEY_UI_THEME, null)
        if (!cached.isNullOrBlank()) return cached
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
        return File(dataRoot, "gemini_api_key.enc").isFile
    }

    fun readCachedResume(): ResumeInfo {
        val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
        return ResumeInfo(
            source = prefs.getString(KEY_RESUME_SOURCE, "syosetu") ?: "syosetu",
            arc = prefs.getInt(KEY_RESUME_ARC, 10),
            chapterKey = prefs.getString(KEY_RESUME_CHAPTER, "1") ?: "1",
            hasHistory = prefs.getBoolean(KEY_RESUME_HAS_HISTORY, false),
            reason = prefs.getString(KEY_RESUME_REASON, "") ?: "",
        )
    }

    fun cacheUiPrefs(
        themeId: String? = null,
        readerThemeId: String? = null,
        hasApiKeys: Boolean? = null,
        resume: ResumeInfo? = null,
    ) {
        val editor = getSharedPreferences(PREFS_NAME, MODE_PRIVATE).edit()
        if (themeId != null) editor.putString(KEY_UI_THEME, themeId)
        if (readerThemeId != null) editor.putString(KEY_UI_READER_THEME, readerThemeId)
        if (hasApiKeys != null) editor.putBoolean(KEY_HAS_API_KEYS, hasApiKeys)
        if (resume != null) {
            editor.putString(KEY_RESUME_SOURCE, resume.source)
            editor.putInt(KEY_RESUME_ARC, resume.arc)
            editor.putString(KEY_RESUME_CHAPTER, resume.chapterKey)
            editor.putBoolean(KEY_RESUME_HAS_HISTORY, resume.hasHistory)
            editor.putString(KEY_RESUME_REASON, resume.reason)
        }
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
        private const val KEY_RESUME_SOURCE = "resume_source"
        private const val KEY_RESUME_ARC = "resume_arc"
        private const val KEY_RESUME_CHAPTER = "resume_chapter"
        private const val KEY_RESUME_HAS_HISTORY = "resume_has_history"
        private const val KEY_RESUME_REASON = "resume_reason"
    }
}
