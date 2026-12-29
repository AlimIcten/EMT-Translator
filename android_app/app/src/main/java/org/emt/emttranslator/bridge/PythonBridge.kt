package org.emt.emttranslator.bridge

import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

class PythonBridge(
    private val dataRoot: File,
    private val seedRoot: File,
    private val ensureRuntime: () -> Unit = {},
) {
    @Volatile
    private var bridgeObj: PyObject? = null

    private fun ensureBridge(): PyObject {
        bridgeObj?.let { return it }
        synchronized(this) {
            bridgeObj?.let { return it }
            ensureRuntime()
            val py = Python.getInstance()
            val mod = py.getModule("src.android_bridge")
            val inst = mod.callAttr("get_bridge", dataRoot.absolutePath, seedRoot.absolutePath)
            bridgeObj = inst
            return inst
        }
    }

    private suspend fun callJson(method: String, vararg args: Any?): JSONObject =
        withContext(Dispatchers.IO) {
            try {
                val raw = ensureBridge().callAttr(method, *args).toString()
                JSONObject(raw)
            } catch (e: Exception) {
                JSONObject().apply {
                    put("ok", false)
                    put("error", e.message ?: "Python köprüsü hatası")
                    put("code", "bridge_error")
                }
            }
        }

    suspend fun getBootstrapState(): JSONObject = callJson("get_bootstrap_state")
    suspend fun getResumeSummary(source: String): JSONObject = callJson("get_resume_summary", source)

    suspend fun startTranslation(
        source: String,
        arc: Int,
        rangeText: String,
        onEvent: (JSONObject) -> Unit,
    ): JSONObject = withContext(Dispatchers.IO) {
        try {
            val cb = EventCallbackAdapter(onEvent)
            val raw = ensureBridge().callAttr("start_translation", source, arc, rangeText, cb).toString()
            JSONObject(raw)
        } catch (e: Exception) {
            JSONObject().apply {
                put("ok", false)
                put("error", e.message ?: "Çeviri başlatılamadı")
            }
        }
    }

    suspend fun attachEventListener(onEvent: (JSONObject) -> Unit): JSONObject =
        withContext(Dispatchers.IO) {
            try {
                val cb = EventCallbackAdapter(onEvent)
                val raw = ensureBridge().callAttr("attach_event_listener", cb).toString()
                JSONObject(raw)
            } catch (e: Exception) {
                JSONObject().apply {
                    put("ok", false)
                    put("error", e.message ?: "Dinleyici bağlanamadı")
                }
            }
        }

    fun detachEventListenerAsync() {
        try {
            bridgeObj?.callAttr("detach_event_listener")
        } catch (_: Exception) {
        }
    }

    suspend fun cancelTranslation(): JSONObject = callJson("cancel_translation")
    suspend fun getTranslationProgress(): JSONObject = callJson("get_translation_progress")
    suspend fun clearLogs(): JSONObject = callJson("clear_logs")

    suspend fun resetChapters(
        source: String,
        arc: Int,
        rangeText: String,
        resetAll: Boolean = false,
    ): JSONObject = callJson("reset_chapters", source, arc, rangeText, resetAll)

    suspend fun getTocChapters(
        source: String,
        arc: Int,
        filterMode: String = "all",
        query: String = "",
    ): JSONObject = callJson("get_toc_chapters", source, arc, filterMode, query)

    suspend fun refreshToc(source: String, arc: Int): JSONObject = callJson("refresh_toc", source, arc)
    suspend fun translateTocTitles(source: String, arc: Int): JSONObject =
        callJson("translate_toc_titles", source, arc)

    suspend fun resetTocTitles(source: String, arc: Int, resetAll: Boolean = false): JSONObject =
        callJson("reset_toc_titles", source, arc, resetAll)

    suspend fun getLibraryEntries(filterMode: String = "all", query: String = ""): JSONObject =
        callJson("get_library_entries", filterMode, query)

    suspend fun getReaderChapter(chapterId: String): JSONObject =
        callJson("get_reader_chapter", chapterId)

    suspend fun toggleRead(chapterId: String): JSONObject =
        callJson("toggle_read", chapterId)

    suspend fun saveReaderPosition(chapterId: String, blockIndex: Int, progress: Double): JSONObject =
        callJson("save_reader_position", chapterId, blockIndex, progress)

    suspend fun exportEpub(chapterId: String, force: Boolean = false): JSONObject =
        if (force) callJson("rebuild_epub", chapterId, true) else callJson("export_epub", chapterId)

    suspend fun tagChapterSpeakers(chapterId: String, force: Boolean = false): JSONObject =
        callJson("tag_chapter_speakers", chapterId, force)

    suspend fun updateParagraphSpeaker(
        chapterId: String,
        paragraphIndex: Int,
        action: String,
        speakerName: String = "",
    ): JSONObject = callJson("update_paragraph_speaker", chapterId, paragraphIndex, action, speakerName)

    suspend fun updateParagraphTranslation(
        chapterId: String,
        paragraphIndex: Int,
        newText: String,
    ): JSONObject = callJson("update_paragraph_translation", chapterId, paragraphIndex, newText)

    suspend fun retranslateParagraph(
        chapterId: String,
        paragraphIndex: Int,
    ): JSONObject = callJson("retranslate_paragraph", chapterId, paragraphIndex)

    suspend fun exportBilingualEpub(chapterId: String): JSONObject =
        callJson("export_bilingual_epub", chapterId)

    suspend fun buildOmnibus(source: String, arc: Int): JSONObject =
        callJson("build_omnibus", source, arc)

    suspend fun deleteChapter(chapterId: String): JSONObject =
        callJson("delete_chapter", chapterId)

    suspend fun deleteOmnibus(epubPath: String): JSONObject =
        callJson("delete_omnibus", epubPath)

    suspend fun getGalleryState(arc: Int, volume: Int = 0): JSONObject =
        callJson("get_gallery_state", arc, if (volume > 0) volume else null)

    suspend fun refreshGallery(arc: Int, volume: Int = 0, force: Boolean = true): JSONObject =
        callJson("refresh_gallery", arc, if (volume > 0) volume else null, force)

    suspend fun ensureGalleryImage(url: String, tier: String = "full"): JSONObject =
        callJson("ensure_gallery_image", url, tier)

    suspend fun clearGalleryCache(): JSONObject =
        callJson("clear_gallery_cache")

    suspend fun getGlossaryEntries(
        filterMode: String = "all",
        query: String = "",
        limit: Int = 300,
        offset: Int = 0,
        category: String = "",
    ): JSONObject = callJson("get_glossary_entries", filterMode, query, limit, offset, category)

    suspend fun upsertGlossaryTerm(
        src: String,
        tr: String,
        category: String = "terms",
        previousSrc: String = "",
    ): JSONObject = callJson("upsert_glossary_term", src, tr, category, previousSrc)

    suspend fun deleteGlossaryTerm(src: String): JSONObject =
        callJson("delete_glossary_term", src)

    suspend fun exportUserGlossaryJson(): JSONObject =
        callJson("export_user_glossary_json")

    suspend fun importUserGlossaryJson(rawJson: String): JSONObject =
        callJson("import_user_glossary_json", rawJson)

    suspend fun auditUserGlossary(): JSONObject =
        callJson("audit_user_glossary")

    suspend fun applyGlossaryAudit(actionsJson: String): JSONObject =
        callJson("apply_glossary_audit", actionsJson)

    suspend fun getGlossarySyncStatus(): JSONObject =
        callJson("get_glossary_sync_status")

    suspend fun syncGlossaryNow(force: Boolean = true): JSONObject =
        callJson("sync_glossary_now", force)

    suspend fun getSettingsSnapshot(): JSONObject =
        callJson("get_settings_snapshot")

    suspend fun saveSetting(key: String, valueJson: String): JSONObject =
        callJson("save_setting", key, valueJson)

    suspend fun addApiKey(key: String): JSONObject =
        callJson("add_api_key", key)

    suspend fun deleteApiKey(index: Int): JSONObject =
        callJson("delete_api_key", index)

    suspend fun reenableApiBlocks(clearCooldowns: Boolean = true): JSONObject =
        callJson("reenable_api_blocks", clearCooldowns)

    suspend fun testApiKey(index: Int): JSONObject =
        callJson("test_api_key", index)

    suspend fun saveModels(models: List<String>): JSONObject {
        val arr = JSONArray()
        models.forEach { arr.put(it) }
        return callJson("save_models", arr.toString())
    }

    suspend fun addModel(modelName: String): JSONObject =
        callJson("add_model", modelName)

    suspend fun deleteModel(modelName: String): JSONObject =
        callJson("delete_model", modelName)

    suspend fun resetModels(): JSONObject =
        callJson("reset_models")

    suspend fun setModelMode(mode: String): JSONObject =
        callJson("set_model_mode", mode)

    suspend fun setAiProvider(provider: String): JSONObject =
        callJson("set_ai_provider", provider)

    suspend fun discoverModels(force: Boolean = true): JSONObject =
        callJson("discover_models", force)

    suspend fun autoRefreshModelsIfDue(): JSONObject =
        callJson("auto_refresh_models_if_due")

    suspend fun checkNewChaptersNow(): JSONObject =
        callJson("check_new_chapters_now")

    suspend fun checkAppUpdateNow(force: Boolean = true): JSONObject =
        callJson("check_app_update_now", force)

    suspend fun downloadAppUpdate(onProgress: (JSONObject) -> Unit): JSONObject =
        withContext(Dispatchers.IO) {
            try {
                val cb = EventCallbackAdapter(onProgress)
                val raw = ensureBridge().callAttr("download_app_update", cb).toString()
                JSONObject(raw)
            } catch (e: Exception) {
                JSONObject().apply {
                    put("ok", false)
                    put("error", e.message ?: "APK indirilemedi")
                }
            }
        }

    suspend fun dismissAppUpdate(version: String): JSONObject =
        callJson("dismiss_app_update", version)

    suspend fun createBackupArchive(includeEpubs: Boolean = false): JSONObject =
        callJson("create_backup_archive", includeEpubs)

    suspend fun restoreBackupArchive(zipPath: String): JSONObject =
        callJson("restore_backup_archive", zipPath)

    suspend fun exportDiagnosticsReport(deviceInfoJson: String = ""): JSONObject =
        callJson("export_diagnostics_report", deviceInfoJson)
}

class EventCallbackAdapter(
    private val callback: (JSONObject) -> Unit,
) {
    @Suppress("unused")
    fun onEvent(jsonStr: String) {
        try {
            callback(JSONObject(jsonStr))
        } catch (_: Exception) {
        }
    }

    @Suppress("unused")
    operator fun invoke(jsonStr: String) = onEvent(jsonStr)
}
