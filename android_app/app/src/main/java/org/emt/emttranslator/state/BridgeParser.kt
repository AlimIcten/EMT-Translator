package org.emt.emttranslator.state

import org.json.JSONArray
import org.json.JSONObject

/**
 * Pure JVM JSON-to-model parser for the Python EMTBridge contract.
 * Kept Android-free so cross-language contract tests run in <3s on JVM without an emulator.
 */
object BridgeParser {
    fun parseIntList(arr: JSONArray?, fallback: List<Int>): List<Int> {
        if (arr == null || arr.length() == 0) return fallback
        return (0 until arr.length()).map { arr.optInt(it) }
    }

    fun parseStringList(arr: JSONArray?): List<String> {
        if (arr == null) return emptyList()
        return (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
    }

    fun parseResume(o: JSONObject): ResumeInfo = ResumeInfo(
        source = o.optString("source", "syosetu"),
        arc = o.optInt("arc", 10),
        chapterKey = o.optString("chapter_key", "1"),
        hasHistory = o.optBoolean("has_history", false),
        lastCompletedArc = if (o.isNull("last_completed_arc")) null else o.optInt("last_completed_arc"),
        lastCompletedKey = if (o.isNull("last_completed_key")) null else o.optString("last_completed_key"),
        resumeIncomplete = o.optBoolean("resume_incomplete", false),
        allCatalogCompleted = o.optBoolean("all_catalog_completed", false),
        reason = o.optString("reason", ""),
    )

    fun parseProgress(o: JSONObject): TranslationProgressInfo = TranslationProgressInfo(
        isRunning = o.optBoolean("is_running", false),
        status = o.optString("status", "Hazır"),
        badge = o.optString("badge", "HAZIR"),
        percent = o.optInt("percent", 0),
        detail = o.optString("detail", ""),
        activeModel = o.optString("active_model", ""),
        rangeLabel = o.optString("range_label", ""),
        activeSource = o.optString("active_source", ""),
        activeArc = o.optInt("active_arc", 0),
        activeRange = o.optString("active_range", ""),
    )

    fun parseGlossaryItems(arr: JSONArray?): List<GlossaryEntryItem> {
        if (arr == null) return emptyList()
        val list = ArrayList<GlossaryEntryItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val cat = o.optString("category", "")
            list.add(
                GlossaryEntryItem(
                    src = o.optString("src", ""),
                    tr = o.optString("tr", ""),
                    category = cat,
                    categoryLabel = o.optString("category_label", cat),
                    isCustom = o.optBoolean("is_custom", false),
                ),
            )
        }
        return list
    }

    fun parseGlossaryAuditReport(res: JSONObject): GlossaryAuditReportState {
        val arr = res.optJSONArray("items") ?: JSONArray()
        val items = ArrayList<GlossaryAuditItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            items.add(
                GlossaryAuditItem(
                    key = o.optString("key", ""),
                    currentTr = o.optString("current_tr", ""),
                    action = o.optString("action", "delete"),
                    suggestedTr = o.optString("suggested_tr", ""),
                    reason = o.optString("reason", ""),
                    source = o.optString("source", "deterministic"),
                    selected = o.optBoolean("selected", true),
                ),
            )
        }
        return GlossaryAuditReportState(
            totalChecked = res.optInt("total_checked", 0),
            cleanCount = res.optInt("clean_count", 0),
            aiUsed = res.optBoolean("ai_used", false),
            aiNote = res.optString("ai_note", ""),
            items = items,
        )
    }

    fun parseAppUpdate(res: JSONObject, silent: Boolean = false): AppUpdateInfo? {
        if (!res.optBoolean("ok", false)) return null
        if (!res.optBoolean("has_update", false)) return null
        if (silent && res.optBoolean("dismissed", false)) return null
        val latest = res.optString("latest_version", "")
        val url = res.optString("release_url", "")
        if (latest.isBlank() || url.isBlank()) return null
        return AppUpdateInfo(
            latestVersion = latest,
            releaseUrl = url,
            apkUrl = res.optString("apk_url", ""),
            notes = res.optString("notes", ""),
        )
    }

    fun parseSettings(res: JSONObject, fallbackTheme: String = "emilia"): SettingsState {
        val keysArr = res.optJSONArray("api_keys") ?: JSONArray()
        val keys = (0 until keysArr.length()).mapNotNull { i ->
            val o = keysArr.optJSONObject(i) ?: return@mapNotNull null
            MaskedApiKey(
                index = o.optInt("index", i),
                label = o.optString("label", "Anahtar #${i + 1}"),
                requests = o.optInt("requests", 0),
                dailyLimit = o.optInt("daily_limit", 2000),
                tokens = o.optInt("tokens", 0),
            )
        }
        val optArr = res.optJSONArray("interval_options") ?: JSONArray()
        val opts = (0 until optArr.length()).mapNotNull { i ->
            val o = optArr.optJSONObject(i) ?: return@mapNotNull null
            IntervalOption(
                hours = o.optInt("hours", 0),
                label = o.optString("label", ""),
            )
        }
        return SettingsState(
            version = res.optString("version", ""),
            uiTheme = res.optString("ui_theme", fallbackTheme).ifBlank { fallbackTheme },
            uiReaderTheme = res.optString("ui_reader_theme", "same"),
            uiReaderFontSize = res.optInt("ui_reader_font_size", 16),
            rpm = res.optInt("rpm", 12),
            updateCheckIntervalHours = res.optInt("update_check_interval_hours", 0),
            updateCheckIntervalLabel = res.optString("update_check_interval_label", "Kapalı"),
            intervalOptions = opts,
            apiKeys = keys,
            models = parseStringList(res.optJSONArray("models")),
        )
    }
}
