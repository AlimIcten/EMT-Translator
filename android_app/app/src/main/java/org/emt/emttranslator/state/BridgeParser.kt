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
        outcome = o.optString("outcome", ""),
        errorCategory = o.optString("error_category", ""),
        errorSummary = o.optString("error_summary", ""),
        suggestedAction = o.optString("suggested_action", ""),
        cooldownSeconds = o.optInt("cooldown_seconds", 0),
        sharedQuotaSuspected = o.optBoolean("shared_quota_suspected", false),
        completedChapters = o.optInt("completed_chapters", 0),
        totalChapters = o.optInt("total_chapters", 0),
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
            val legacyReqs = o.optInt("requests", 0)
            val legacyToks = o.optInt("tokens", 0)
            val dailyReqs = if (o.has("daily_requests")) o.optInt("daily_requests", 0) else legacyReqs
            val dailyToks = o.optInt("daily_tokens", 0)
            val totalReqs = if (o.has("total_requests")) o.optInt("total_requests", dailyReqs) else legacyReqs
            val totalToks = if (o.has("total_tokens")) o.optInt("total_tokens", legacyToks) else legacyToks
            MaskedApiKey(
                index = o.optInt("index", i),
                label = o.optString("label", "Anahtar #${i + 1}"),
                requests = dailyReqs,
                dailyLimit = o.optInt("daily_limit", 2000),
                tokens = totalToks,
                dailyRequests = dailyReqs,
                dailyTokens = dailyToks,
                totalRequests = totalReqs,
                totalTokens = totalToks,
                failedRequests = o.optInt("failed_requests", 0),
                unknownRequests = o.optInt("unknown_requests", 0),
                isDisabled = o.optBoolean("is_disabled", false),
                cooldownSeconds = o.optInt("cooldown_seconds", 0),
                effectiveCooldownSeconds = o.optInt("effective_cooldown_seconds", 0),
                blockedModelsCount = o.optInt("blocked_models_count", 0),
                blockReason = o.optString("block_reason", ""),
                statusCode = o.optString("status_code", "active").ifBlank { "active" },
                statusLabel = o.optString("status_label", "Aktif").ifBlank { "Aktif" },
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
        val tiersObj = res.optJSONObject("model_tiers")
        val tiersMap = mutableMapOf<String, String>()
        if (tiersObj != null) {
            val it = tiersObj.keys()
            while (it.hasNext()) {
                val k = it.next()
                tiersMap[k] = tiersObj.optString(k, "balanced")
            }
        }
        val rpmsObj = res.optJSONObject("model_rpms")
        val rpmsMap = mutableMapOf<String, Int>()
        if (rpmsObj != null) {
            val it = rpmsObj.keys()
            while (it.hasNext()) {
                val k = it.next()
                val v = rpmsObj.optInt(k, 0)
                if (v > 0) rpmsMap[k] = v
            }
        }
        val provArr = res.optJSONArray("provider_options")
        val provOpts = mutableListOf<ProviderOption>()
        if (provArr != null) {
            for (i in 0 until provArr.length()) {
                val p = provArr.optJSONObject(i) ?: continue
                val pid = p.optString("id", "").trim()
                if (pid.isNotBlank()) {
                    provOpts.add(
                        ProviderOption(
                            id = pid,
                            label = p.optString("label", pid),
                            protocol = p.optString("protocol", "openai"),
                            defaultRpm = p.optInt("default_rpm", 30),
                            keyHint = p.optString("key_hint", "sk-..."),
                            docsHint = p.optString("docs_hint", ""),
                            supportsThinking = p.optBoolean("supports_thinking", false),
                        ),
                    )
                }
            }
        }
        val trThink = res.optString("translation_thinking_level", "low").ifBlank { "low" }
        val spkThink = res.optString("speaker_thinking_level", trThink).ifBlank { trThink }
        return SettingsState(
            version = res.optString("version", ""),
            aiProvider = res.optString("ai_provider", "gemini").ifBlank { "gemini" },
            aiProviderLabel = res.optString("ai_provider_label", "Google Gemini").ifBlank { "Google Gemini" },
            customApiBaseUrl = res.optString("custom_api_base_url", ""),
            providerOptions = provOpts,
            uiTheme = res.optString("ui_theme", fallbackTheme).ifBlank { fallbackTheme },
            uiReaderTheme = res.optString("ui_reader_theme", "same"),
            uiReaderFontSize = res.optInt("ui_reader_font_size", 16),
            rpm = res.optInt("rpm", 12),
            updateCheckIntervalHours = res.optInt("update_check_interval_hours", 0),
            updateCheckIntervalLabel = res.optString("update_check_interval_label", "Kapalı"),
            intervalOptions = opts,
            apiKeys = keys,
            models = parseStringList(res.optJSONArray("models")),
            modelMode = res.optString("model_mode", "quality").ifBlank { "quality" },
            autoUpdateModels = res.optBoolean("auto_update_models", true),
            autoTagSpeakers = res.optBoolean("auto_tag_speakers", false),
            includeSpeakersInEpub = res.optBoolean("include_speakers_in_epub", true),
            includeBilingualEpub = res.optBoolean("include_bilingual_epub", false),
            advancedQualityMode = res.optBoolean("advanced_quality_mode", false),
            layerCPreSpeaker = res.optBoolean("layer_c_pre_speaker", true),
            layerCSelectivePolish = res.optBoolean("layer_c_selective_polish", true),
            translationThinkingLevel = trThink,
            speakerThinkingLevel = spkThink,
            translationBatchChars = res.optInt("translation_batch_chars", 5000).coerceIn(1500, 10000),
            translationChunkSize = res.optInt("translation_chunk_size", 18).coerceIn(6, 35),
            speakerWindowSize = res.optInt("speaker_window_size", 80).coerceIn(30, 120),
            modelTiers = tiersMap,
            modelRpms = rpmsMap,
            modelsLastDiscoveredAt = res.optString("models_last_discovered_at", ""),
        )
    }
}
