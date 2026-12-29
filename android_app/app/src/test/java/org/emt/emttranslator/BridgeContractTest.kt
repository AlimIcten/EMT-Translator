package org.emt.emttranslator

import org.emt.emttranslator.state.BridgeParser
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Fast JVM cross-language JSON contract tests verifying that Kotlin BridgeParser
 * accurately decodes the exact JSON shapes produced by Python src/android_bridge.py.
 */
class BridgeContractTest {

    @Test
    fun parseResume_handlesCompletedAndNullFields() {
        val raw = JSONObject(
            """
            {
              "source": "syosetu",
              "arc": 10,
              "chapter_key": "43.5",
              "has_history": true,
              "last_completed_arc": 10,
              "last_completed_key": "43",
              "resume_incomplete": false,
              "all_catalog_completed": false,
              "reason": "Sıradaki bölüm hazır"
            }
            """.trimIndent(),
        )
        val res = BridgeParser.parseResume(raw)
        assertEquals("syosetu", res.source)
        assertEquals(10, res.arc)
        assertEquals("43.5", res.chapterKey)
        assertTrue(res.hasHistory)
        assertEquals(10, res.lastCompletedArc)
        assertEquals("43", res.lastCompletedKey)
        assertFalse(res.resumeIncomplete)

        val empty = JSONObject(
            """
            {
              "source": "wct",
              "arc": 9,
              "chapter_key": "0",
              "has_history": false,
              "last_completed_arc": null,
              "last_completed_key": null
            }
            """.trimIndent(),
        )
        val resEmpty = BridgeParser.parseResume(empty)
        assertEquals("0", resEmpty.chapterKey)
        assertNull(resEmpty.lastCompletedArc)
        assertNull(resEmpty.lastCompletedKey)

        val completed = JSONObject(
            """
            {
              "source": "syosetu",
              "arc": 10,
              "chapter_key": "",
              "has_history": true,
              "last_completed_arc": 10,
              "last_completed_key": "50",
              "resume_incomplete": false,
              "all_catalog_completed": true,
              "reason": "Arc 10 fihristi tamamlandı"
            }
            """.trimIndent(),
        )
        val resCompleted = BridgeParser.parseResume(completed)
        assertTrue(resCompleted.allCatalogCompleted)
        assertEquals("", resCompleted.chapterKey)
    }

    @Test
    fun parseAppUpdate_respectsDismissedFlagInSilentMode() {
        val dismissedPayload = JSONObject(
            """
            {
              "ok": true,
              "has_update": true,
              "dismissed": true,
              "current_version": "2.2.0",
              "latest_version": "2.3.0",
              "release_url": "https://github.com/AlimIcten/ReZero_APKv3/releases/tag/v2.3.0",
              "apk_url": "https://github.com/AlimIcten/ReZero_APKv3/releases/download/v2.3.0/EMT.apk",
              "notes": "Yenilikler"
            }
            """.trimIndent(),
        )
        assertNull(BridgeParser.parseAppUpdate(dismissedPayload, silent = true))
        val forced = BridgeParser.parseAppUpdate(dismissedPayload, silent = false)
        assertNotNull(forced)
        assertEquals("2.3.0", forced!!.latestVersion)
    }

    @Test
    fun parseGlossaryAuditReport_decodesDeleteAndFixItems() {
        val payload = JSONObject(
            """
            {
              "ok": true,
              "total_checked": 4,
              "clean_count": 2,
              "ai_used": true,
              "ai_note": "",
              "items": [
                {
                  "key": "<X>家",
                  "current_tr": "Hanedanı",
                  "action": "delete",
                  "suggested_tr": "",
                  "reason": "Şablon yer tutucu",
                  "source": "deterministic",
                  "selected": true
                },
                {
                  "key": "Feathered Mole",
                  "current_tr": "Kanatlı Ejder",
                  "action": "fix",
                  "suggested_tr": "Kanatlı Köstebek",
                  "reason": "Yanlış çeviri",
                  "source": "ai",
                  "selected": true
                }
              ]
            }
            """.trimIndent(),
        )
        val report = BridgeParser.parseGlossaryAuditReport(payload)
        assertEquals(4, report.totalChecked)
        assertEquals(2, report.cleanCount)
        assertTrue(report.aiUsed)
        assertEquals(2, report.items.size)
        assertEquals("delete", report.items[0].action)
        assertEquals("Kanatlı Köstebek", report.items[1].suggestedTr)
    }

    @Test
    fun parseSettings_decodesMaskedKeysAndModelsWithoutSecrets() {
        val payload = JSONObject(
            """
            {
              "ok": true,
              "version": "2.3.0",
              "secret_storage_error": "",
              "ai_provider": "deepseek",
              "ai_provider_label": "DeepSeek",
              "custom_api_base_url": "",
              "provider_options": [{"id": "gemini", "label": "Google Gemini", "protocol": "gemini", "default_rpm": 5, "key_hint": "AIza...", "docs_hint": "aistudio.google.com", "supports_thinking": true}, {"id": "deepseek", "label": "DeepSeek", "protocol": "openai", "default_rpm": 60, "key_hint": "sk-...", "docs_hint": "platform.deepseek.com", "supports_thinking": true}],
              "ui_theme": "beatrice",
              "ui_reader_theme": "subaru",
              "ui_reader_font_size": 18,
              "rpm": 15,
              "update_check_interval_hours": 12,
              "update_check_interval_label": "12 Saatte 1",
              "interval_options": [{"hours": 0, "label": "Kapalı"}, {"hours": 12, "label": "12 Saatte 1"}],
              "api_keys": [{
                "index": 0,
                "label": "Anahtar #1 · AIza…9999",
                "requests": 42,
                "daily_limit": 2000,
                "tokens": 12345,
                "daily_requests": 42,
                "daily_tokens": 3456,
                "total_requests": 200,
                "total_tokens": 12345,
                "failed_requests": 2,
                "blocked_models_count": 1
              }],
              "models": ["gemini-4-helium", "gemini-4-hydrogen", "gemini-3.5-flash-lite"],
              "model_mode": "quality",
              "auto_update_models": true,
              "auto_tag_speakers": true,
              "include_speakers_in_epub": true,
              "translation_thinking_level": "minimal",
              "speaker_thinking_level": "high",
              "translation_batch_chars": 7500,
              "translation_chunk_size": 24,
              "speaker_window_size": 100,
              "model_tiers": {"gemini-4-helium": "smart", "gemini-4-hydrogen": "smart", "gemini-3.5-flash-lite": "lite"},
              "model_rpms": {"gemini-4-helium": 5, "gemini-4-hydrogen": 5, "gemini-3.5-flash-lite": 15},
              "models_last_discovered_at": "2026-12-21T12:00:00+00:00"
            }
            """.trimIndent(),
        )
        val st = BridgeParser.parseSettings(payload)
        assertEquals("beatrice", st.uiTheme)
        assertEquals("subaru", st.uiReaderTheme)
        assertEquals(18, st.uiReaderFontSize)
        assertEquals(15, st.rpm)
        assertEquals(1, st.apiKeys.size)
        assertEquals(42, st.apiKeys[0].dailyRequests)
        assertEquals(3456, st.apiKeys[0].dailyTokens)
        assertEquals(200, st.apiKeys[0].totalRequests)
        assertEquals(12345, st.apiKeys[0].totalTokens)
        assertEquals(2, st.apiKeys[0].failedRequests)
        assertEquals(1, st.apiKeys[0].blockedModelsCount)
        assertEquals(listOf("gemini-4-helium", "gemini-4-hydrogen", "gemini-3.5-flash-lite"), st.models)
        assertEquals("quality", st.modelMode)
        assertTrue(st.autoUpdateModels)
        assertTrue(st.autoTagSpeakers)
        assertEquals("minimal", st.translationThinkingLevel)
        assertEquals("high", st.speakerThinkingLevel)
        assertEquals("deepseek", st.aiProvider)
        assertEquals("DeepSeek", st.aiProviderLabel)
        assertEquals(2, st.providerOptions.size)
        assertEquals(7500, st.translationBatchChars)
        assertEquals(24, st.translationChunkSize)
        assertEquals(100, st.speakerWindowSize)
        assertEquals("smart", st.modelTiers["gemini-4-helium"])
        assertEquals("lite", st.modelTiers["gemini-3.5-flash-lite"])
        assertEquals(5, st.modelRpms["gemini-4-helium"])
        assertEquals(15, st.modelRpms["gemini-3.5-flash-lite"])
    }

    @Test
    fun parseProgress_and_maskedKeyHealth_decodesStructuredOutcome() {
        val progPayload = JSONObject(
            """
            {
              "is_running": false,
              "status": "Tüm anahtarların günlük API kotası doldu.",
              "badge": "KOTA DOLDU",
              "percent": 40,
              "detail": "1/2 Blm",
              "active_model": "gemini-4-helium",
              "outcome": "exhausted",
              "error_category": "daily_quota",
              "error_summary": "Tüm anahtarların günlük API kotası doldu. En erken açılma: ~4s 12dk.",
              "suggested_action": "reenable_blocks",
              "cooldown_seconds": 15120,
              "shared_quota_suspected": true,
              "completed_chapters": 1,
              "total_chapters": 2
            }
            """.trimIndent(),
        )
        val prog = BridgeParser.parseProgress(progPayload)
        assertFalse(prog.isRunning)
        assertEquals("KOTA DOLDU", prog.badge)
        assertEquals(40, prog.percent)
        assertEquals("exhausted", prog.outcome)
        assertEquals("daily_quota", prog.errorCategory)
        assertEquals("reenable_blocks", prog.suggestedAction)
        assertEquals(15120, prog.cooldownSeconds)
        assertTrue(prog.sharedQuotaSuspected)
        assertEquals(1, prog.completedChapters)
        assertEquals(2, prog.totalChapters)

        val settingsPayload = JSONObject(
            """
            {
              "ok": true,
              "api_keys": [{
                "index": 0,
                "label": "Anahtar #1 · AIza…9999",
                "daily_requests": 50,
                "daily_limit": 2000,
                "total_requests": 100,
                "total_tokens": 5000,
                "is_disabled": true,
                "cooldown_seconds": 0,
                "effective_cooldown_seconds": 1800,
                "blocked_models_count": 2,
                "block_reason": "auth_invalid",
                "status_code": "auth_invalid",
                "status_label": "Geçersiz Anahtar (401)"
              }]
            }
            """.trimIndent(),
        )
        val st = BridgeParser.parseSettings(settingsPayload)
        assertEquals("auth_invalid", st.apiKeys[0].statusCode)
        assertEquals("Geçersiz Anahtar (401)", st.apiKeys[0].statusLabel)
        assertEquals("auth_invalid", st.apiKeys[0].blockReason)
        assertEquals(1800, st.apiKeys[0].effectiveCooldownSeconds)
    }

    @Test
    fun parseSettings_acceptsAllNewCharacterThemeIds() {
        for (themeId in listOf("reinhard", "priscilla", "al", "madelyn")) {
            val payload = JSONObject(
                """
                {
                  "ok": true,
                  "ui_theme": "$themeId",
                  "ui_reader_theme": "$themeId"
                }
                """.trimIndent(),
            )
            val st = BridgeParser.parseSettings(payload)
            assertEquals(themeId, st.uiTheme)
            assertEquals(themeId, st.uiReaderTheme)
        }
    }

    @Test
    fun parseSettings_decodesOptionalLayerCFlagsWithSafeDefaults() {
        val defaultPayload = JSONObject("""{"ok": true}""")
        val defSt = BridgeParser.parseSettings(defaultPayload)
        assertFalse(defSt.advancedQualityMode)
        assertTrue(defSt.layerCPreSpeaker)
        assertTrue(defSt.layerCSelectivePolish)
        assertFalse(defSt.includeBilingualEpub)

        val enabledPayload = JSONObject(
            """
            {
              "ok": true,
              "advanced_quality_mode": true,
              "layer_c_pre_speaker": false,
              "layer_c_selective_polish": true,
              "include_bilingual_epub": true
            }
            """.trimIndent(),
        )
        val enSt = BridgeParser.parseSettings(enabledPayload)
        assertTrue(enSt.advancedQualityMode)
        assertFalse(enSt.layerCPreSpeaker)
        assertTrue(enSt.layerCSelectivePolish)
        assertTrue(enSt.includeBilingualEpub)
    }
}
