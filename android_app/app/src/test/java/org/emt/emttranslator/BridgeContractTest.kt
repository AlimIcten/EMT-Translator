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
              "ui_theme": "beatrice",
              "ui_reader_theme": "subaru",
              "ui_reader_font_size": 18,
              "rpm": 15,
              "update_check_interval_hours": 12,
              "update_check_interval_label": "12 Saatte 1",
              "interval_options": [{"hours": 0, "label": "Kapalı"}, {"hours": 12, "label": "12 Saatte 1"}],
              "api_keys": [{"index": 0, "label": "Anahtar #1 · AIza…9999", "requests": 42, "daily_limit": 2000, "tokens": 12345}],
              "models": ["gemini-2.5-flash", "gemini-2.5-pro"]
            }
            """.trimIndent(),
        )
        val st = BridgeParser.parseSettings(payload)
        assertEquals("beatrice", st.uiTheme)
        assertEquals("subaru", st.uiReaderTheme)
        assertEquals(18, st.uiReaderFontSize)
        assertEquals(15, st.rpm)
        assertEquals(1, st.apiKeys.size)
        assertEquals(42, st.apiKeys[0].requests)
        assertEquals(listOf("gemini-2.5-flash", "gemini-2.5-pro"), st.models)
    }
}
