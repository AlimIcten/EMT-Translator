"""Unit tests for the pure-Python JSON EMTBridge (Chaquopy/Compose facade)."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.android_bridge import EMTBridge
from src.checkpoint import TranslationState
from src.config import DEFAULT_GEMINI_MODELS
from src.update_checker import UpdateCheckResult


class AndroidBridgeTests(unittest.TestCase):
    def _make_bridge(self, root: Path) -> EMTBridge:
        (root / "glossary.json").write_text(
            json.dumps({"characters": {"Subaru": "Subaru"}, "terms": {"Witchbeast": "Cadı Canavarı"}}),
            encoding="utf-8",
        )
        return EMTBridge(str(root))

    def test_bootstrap_and_settings_theme_roundtrip_without_exposing_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                boot = json.loads(bridge.get_bootstrap_state())
                self.assertTrue(boot["ok"])
                self.assertEqual(boot["ui_theme"], "emilia")
                self.assertEqual(boot["ui_reader_theme"], "same")

                saved = json.loads(bridge.save_setting("ui_theme", json.dumps("beatrice")))
                self.assertTrue(saved["ok"])
                saved_r = json.loads(bridge.save_setting("ui_reader_theme", json.dumps("subaru")))
                self.assertTrue(saved_r["ok"])
                saved_i = json.loads(bridge.save_setting("update_check_interval_hours", json.dumps(12)))
                self.assertTrue(saved_i["ok"])

                snap_raw = bridge.get_settings_snapshot()
                snap = json.loads(snap_raw)
                self.assertTrue(snap["ok"])
                self.assertEqual(snap["ui_theme"], "beatrice")
                self.assertEqual(snap["ui_reader_theme"], "subaru")
                self.assertEqual(snap["update_check_interval_hours"], 12)
                self.assertEqual(snap["update_check_interval_label"], "12 Saatte 1")
                self.assertGreaterEqual(len(snap["interval_options"]), 4)

                # New character themes (v2.6.3)
                for theme_id in ("reinhard", "priscilla", "al", "madelyn"):
                    self.assertTrue(json.loads(bridge.save_setting("ui_theme", json.dumps(theme_id)))["ok"])
                    self.assertTrue(json.loads(bridge.save_setting("ui_reader_theme", json.dumps(theme_id)))["ok"])
                    s_cur = json.loads(bridge.get_settings_snapshot())
                    self.assertEqual(s_cur["ui_theme"], theme_id)
                    self.assertEqual(s_cur["ui_reader_theme"], theme_id)
                self.assertFalse(json.loads(bridge.save_setting("ui_theme", json.dumps("invalid_theme")))["ok"])
                self.assertFalse(json.loads(bridge.save_setting("ui_reader_theme", json.dumps("invalid_theme")))["ok"])
            finally:
                bridge.close()

    def test_library_reader_and_glossary_crud_via_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                cp_mgr = bridge.session.checkpoint_manager()
                state1 = TranslationState(
                    arc_number=10,
                    chapter_id="arc10_chapter42",
                    chapter_key="42",
                    source_type="syosetu",
                    translated_chapter_title="Önceki Bölüm",
                    total_paragraphs=1,
                    current_index=1,
                    original_paragraphs=["P0"],
                    translated_paragraphs=["Önceki paragraf."],
                    status="completed",
                    title_status="completed",
                    text_status="completed",
                )
                state2 = TranslationState(
                    arc_number=10,
                    chapter_id="arc10_chapter43",
                    chapter_key="43",
                    source_type="syosetu",
                    translated_chapter_title='Karışım "Clarissa"',
                    total_paragraphs=3,
                    current_index=3,
                    original_paragraphs=["P1", "P2", "P3"],
                    translated_paragraphs=["Birinci paragraf.", "[MERGED]", "İkinci paragraf."],
                    status="completed",
                    title_status="completed",
                    text_status="completed",
                )
                cp_mgr.save(state1)
                cp_mgr.save(state2)

                lib = json.loads(bridge.get_library_entries("completed", "clarissa"))
                self.assertTrue(lib["ok"])
                self.assertEqual(lib["completed_count"], 2)
                self.assertEqual(len(lib["items"]), 1)
                self.assertEqual(lib["items"][0]["chapter_id"], "arc10_chapter43")

                reader = json.loads(bridge.get_reader_chapter("arc10_chapter43"))
                self.assertTrue(reader["ok"])
                self.assertEqual(len(reader["blocks"]), 2)  # [MERGED] filtered out
                self.assertEqual(reader["prev_chapter_id"], "arc10_chapter42")
                self.assertEqual(reader["next_chapter_id"], "")
                self.assertFalse(reader["is_read"])

                toggled = json.loads(bridge.toggle_read("arc10_chapter43"))
                self.assertTrue(toggled["ok"])
                self.assertTrue(toggled["is_read"])

                pos = json.loads(bridge.save_reader_position("arc10_chapter43", 1, 0.5))
                self.assertTrue(pos["ok"])
                reader2 = json.loads(bridge.get_reader_chapter("arc10_chapter43"))
                self.assertEqual(reader2["saved_block_index"], 1)
                self.assertAlmostEqual(reader2["saved_progress"], 0.5, places=2)

                # Rebuild EPUB produces absolute path matching library lookup
                epub_res = json.loads(bridge.rebuild_epub("arc10_chapter43"))
                self.assertTrue(epub_res["ok"])
                self.assertTrue(Path(epub_res["epub_path"]).is_file())
                lib_after = json.loads(bridge.get_library_entries("completed", "clarissa"))
                self.assertEqual(lib_after["items"][0]["epub_path"], epub_res["epub_path"])

                up = json.loads(bridge.upsert_glossary_term("クラリッサ", "Clarissa", "characters"))
                self.assertTrue(up["ok"])
                gl = json.loads(bridge.get_glossary_entries("custom", "Clarissa"))
                self.assertTrue(gl["ok"])
                self.assertEqual(gl["total"], 1)
                self.assertEqual(gl["items"][0]["category_label"], "Özel")

                # Invalid term must return ok=False, not silent success
                bad_gl = json.loads(bridge.upsert_glossary_term("a", "b"))
                self.assertFalse(bad_gl["ok"])

                # Export / import JSON roundtrip
                exp = json.loads(bridge.export_user_glossary_json())
                self.assertTrue(exp["ok"])
                self.assertEqual(exp["count"], 1)

                dl = json.loads(bridge.delete_glossary_term("クラリッサ"))
                self.assertTrue(dl["ok"])

                imp = json.loads(bridge.import_user_glossary_json(exp["json_text"]))
                self.assertTrue(imp["ok"])
                self.assertEqual(imp["imported"], 1)
            finally:
                bridge.close()

    def test_multi_api_key_merge_delete_and_model_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                r1 = json.loads(bridge.add_api_key("TEST_KEY_ONE_1111111111"))
                self.assertTrue(r1["ok"])
                self.assertEqual(len(r1["api_keys"]), 1)

                r2 = json.loads(bridge.add_api_key("TEST_KEY_TWO_2222222222, TEST_KEY_THREE_3333333"))
                self.assertTrue(r2["ok"])
                self.assertEqual(len(r2["api_keys"]), 3)
                self.assertEqual(r2["api_keys"][0]["daily_limit"], 2000)

                dup = json.loads(bridge.add_api_key("TEST_KEY_TWO_2222222222"))
                self.assertFalse(dup["ok"])
                self.assertEqual(dup["code"], "duplicate")

                # Deleting middle key preserves both first and third keys
                r3 = json.loads(bridge.delete_api_key(1))
                self.assertTrue(r3["ok"])
                self.assertEqual(len(r3["api_keys"]), 2)
                self.assertIn("1111", r3["api_keys"][0]["label"])
                self.assertIn("3333", r3["api_keys"][1]["label"])

                # Model add / reorder / delete / reset actually persists via cfg.models
                added = json.loads(bridge.add_model("gemini-2.5-pro-custom"))
                self.assertTrue(added["ok"])
                self.assertIn("gemini-2.5-pro-custom", added["models"])

                reordered = ["gemini-2.5-pro-custom"] + [m for m in added["models"] if m != "gemini-2.5-pro-custom"]
                saved = json.loads(bridge.save_models(json.dumps(reordered)))
                self.assertTrue(saved["ok"])

                snap = json.loads(bridge.get_settings_snapshot())
                self.assertEqual(snap["models"][0], "gemini-2.5-pro-custom")

                deleted = json.loads(bridge.delete_model("gemini-2.5-pro-custom"))
                self.assertTrue(deleted["ok"])
                self.assertNotIn("gemini-2.5-pro-custom", deleted["models"])

                reset = json.loads(bridge.reset_models())
                self.assertTrue(reset["ok"])
                self.assertEqual(reset["models"], list(DEFAULT_GEMINI_MODELS))
            finally:
                bridge.close()

    def test_resume_summary_and_update_checker_dataclass_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                cp_mgr = bridge.session.checkpoint_manager()
                cp_mgr.save(TranslationState(
                    arc_number=8,
                    chapter_id="arc8_chapter7",
                    chapter_key="7",
                    source_type="syosetu",
                    translated_chapter_title="Todd Fang",
                    total_paragraphs=7,
                    current_index=7,
                    original_paragraphs=["p"] * 7,
                    translated_paragraphs=["t"] * 7,
                    status="completed",
                    title_status="completed",
                    text_status="completed",
                ))
                res = json.loads(bridge.get_resume_summary("syosetu"))
                self.assertTrue(res["ok"])
                self.assertEqual(res["resume"]["arc"], 8)
                self.assertEqual(res["resume"]["chapter_key"], "8")
                self.assertTrue(res["resume"]["has_history"])
                self.assertEqual(res["resume"]["last_completed_key"], "7")

                fake_upd = UpdateCheckResult(
                    arc_number=10,
                    wct_arc=10,
                    wct_latest="55",
                    has_new_wct=True,
                    pending_count=2,
                    notification_title="Yeni bölüm",
                    notification_body="WCT Arc 10 Bölüm 55",
                )
                with patch.object(bridge.session, "check_for_new_chapters", return_value=fake_upd):
                    chk = json.loads(bridge.check_new_chapters_now())
                    self.assertTrue(chk["ok"])
                    self.assertTrue(chk["has_new"])
                    self.assertEqual(chk["new_count"], 2)
                    self.assertIn("55", chk["summary"])
            finally:
                bridge.close()

    def test_translation_progress_callback_accepts_3_args_and_logs_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                bridge.add_api_key("TEST_KEY_ONE_1111111111")
                events = []

                class _FakePipeline:
                    def __init__(self, status_callback=None, progress_callback=None, **_kw):
                        self._status = status_callback
                        self._progress = progress_callback

                    async def translate_arc_range(self, *, range_progress_cb=None, chapter_progress_cb=None, **_kw):
                        bridge.session.logger.info("Test log satırı")
                        if range_progress_cb:
                            range_progress_cb(1, 1, "Bölüm 7")
                        if self._status:
                            self._status("Çevriliyor: Arc 8 Bölüm 7")
                        if chapter_progress_cb:
                            chapter_progress_cb(3, 7, "Kalan: ~10 sn | gemini-2.5-flash")
                        if self._status:
                            self._status("İşlem bitti: 1/1 bölüm çevrildi")

                with patch.object(bridge.session, "create_pipeline", side_effect=lambda **kw: _FakePipeline(**kw)):
                    res = json.loads(bridge.start_translation("syosetu", 8, "7", event_cb=lambda raw: events.append(json.loads(raw))))
                    self.assertTrue(res["ok"])
                    bridge._worker.join(timeout=5.0)

                prog_res = json.loads(bridge.get_translation_progress())
                self.assertEqual(prog_res["progress"]["badge"], "TAMAMLANDI")
                self.assertEqual(prog_res["progress"]["percent"], 100)
                self.assertTrue(any("Test log satırı" in line for line in prog_res["logs"]))
                self.assertTrue(any(e["type"] == "progress" and e["percent"] == 43 for e in events))
                self.assertTrue(any(e["type"] == "log" for e in events))
            finally:
                bridge.close()

    def test_start_translation_rejects_invalid_range_and_missing_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                bad = json.loads(bridge.start_translation("syosetu", 10, "50-40"))
                self.assertFalse(bad["ok"])
                self.assertEqual(bad["code"], "invalid_range")

                no_key = json.loads(bridge.start_translation("syosetu", 10, "44"))
                self.assertFalse(no_key["ok"])
                self.assertEqual(no_key["code"], "no_api_key")
            finally:
                bridge.close()

    def test_all_kotlin_bridge_endpoints_succeed_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                self.assertTrue(json.loads(bridge.get_toc_chapters("syosetu", 10, "all", ""))["ok"])
                self.assertTrue(json.loads(bridge.get_gallery_state(10))["ok"])
                sync_st = json.loads(bridge.get_glossary_sync_status())
                self.assertTrue(sync_st["ok"])
                self.assertNotIn("{", sync_st["status"]["label"])
                gl_all = json.loads(bridge.get_glossary_entries("base", ""))
                self.assertTrue(gl_all["ok"])
                self.assertIn("total_all", gl_all)
                self.assertIn("base_count", gl_all)
                self.assertTrue(json.loads(bridge.cancel_translation())["ok"])
                self.assertTrue(json.loads(bridge.get_translation_progress())["ok"])
                self.assertTrue(json.loads(bridge.save_setting("rpm", "15"))["ok"])
                snap = json.loads(bridge.get_settings_snapshot())
                self.assertTrue(snap["ok"])
                self.assertEqual(snap["rpm"], 15)
                omni = json.loads(bridge.build_omnibus("syosetu", 10))
                self.assertFalse(omni["ok"])
                self.assertEqual(omni["code"], "empty")

                no_apk = json.loads(bridge.download_app_update())
                self.assertFalse(no_apk["ok"])
                self.assertEqual(no_apk["code"], "no_apk")
            finally:
                bridge.close()

    def test_translate_toc_titles_awaits_coroutine_and_returns_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                toc = bridge.session.get_toc_manager()

                async def fake_translate(src, arc_num):
                    self.assertEqual((src, arc_num), ("syosetu", 10))
                    return 4

                with patch.object(toc, "translate_missing_titles", side_effect=fake_translate):
                    res = json.loads(bridge.translate_toc_titles("syosetu", 10))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["translated"], 4)
            finally:
                bridge.close()

    def test_settings_model_mode_discovery_and_speaker_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                bridge.add_api_key("TEST_KEY_ONE_1111111111")
                snap = json.loads(bridge.get_settings_snapshot())
                self.assertTrue(snap["ok"])
                self.assertEqual(snap["model_mode"], "quality")
                self.assertIn("daily_tokens", snap["api_keys"][0])
                self.assertIn("total_tokens", snap["api_keys"][0])
                self.assertIn("model_tiers", snap)

                q_res = json.loads(bridge.set_model_mode("quota"))
                self.assertTrue(q_res["ok"])
                self.assertEqual(q_res["model_mode"], "quota")
                self.assertIn("lite", q_res["models"][0])

                # Custom reorder sets model_mode = custom
                custom_order = list(reversed(q_res["models"]))
                s_res = json.loads(bridge.save_models(json.dumps(custom_order)))
                self.assertTrue(s_res["ok"])
                self.assertEqual(s_res["model_mode"], "custom")

                # Reset restores quality mode defaults
                r_res = json.loads(bridge.reset_models())
                self.assertTrue(r_res["ok"])
                self.assertEqual(r_res["model_mode"], "quality")
                self.assertEqual(r_res["models"], list(DEFAULT_GEMINI_MODELS))

                # Speaker tagging + manual update + reader metadata roundtrip
                cp_mgr = bridge.session.checkpoint_manager()
                st = TranslationState(
                    arc_number=10,
                    chapter_id="arc10_chapter1",
                    chapter_key="1",
                    source_type="syosetu",
                    translated_chapter_title="Başlık",
                    total_paragraphs=2,
                    current_index=2,
                    original_paragraphs=["スバルは笑った。", "「エミリア！」"],
                    translated_paragraphs=["Subaru güldü.", "“Emilia!”"],
                    status="completed",
                    title_status="completed",
                    text_status="completed",
                )
                cp_mgr.save(st)

                async def fake_tag(state, **kwargs):
                    state.paragraph_speakers["1"] = {
                        "speaker": "Subaru",
                        "confidence": 0.96,
                        "reason": "Önceki satırda Subaru güldü.",
                        "status": "suggested",
                    }
                    kwargs["checkpoint_manager"].save(state)
                    return {"tagged_count": 1, "dialogue_count": 1, "model_used": "gemini-4-hydrogen", "smart_models": ["gemini-4-hydrogen"]}

                with patch("src.speaker_tagger.tag_chapter_speakers", side_effect=fake_tag):
                    t_res = json.loads(bridge.tag_chapter_speakers("arc10_chapter1"))
                self.assertTrue(t_res["ok"], t_res)
                self.assertEqual(t_res["tagged_count"], 1)

                reader = json.loads(bridge.get_reader_chapter("arc10_chapter1"))
                self.assertEqual(reader["speaker_count"], 1)
                self.assertEqual(reader["blocks"][1]["speaker"], "Subaru")
                self.assertEqual(reader["blocks"][1]["paragraph_index"], 1)

                upd = json.loads(bridge.update_paragraph_speaker("arc10_chapter1", 1, "change", "Natsuki"))
                self.assertTrue(upd["ok"])
                self.assertEqual(upd["speaker"], "Natsuki")
                self.assertEqual(upd["speaker_status"], "approved")

                lib = json.loads(bridge.get_library_entries("completed"))
                self.assertEqual(lib["items"][0]["speaker_count"], 1)
            finally:
                bridge.close()

    def test_v254_validation_friendly_errors_busy_guards_and_glossary_rename(self):
        import urllib.error
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmp:
            bridge = self._make_bridge(Path(tmp))
            try:
                # 1. API key validation rejects whitespace, URLs, too short, and bad symbols
                for bad_key in ("short_key", "https://example.com/key", "AIza bad key with spaces 123", "AIza!@#$%^&*()12345678"):
                    res = json.loads(bridge.add_api_key(bad_key))
                    self.assertFalse(res["ok"], bad_key)
                    self.assertEqual(res["code"], "invalid", bad_key)

                # 2. _friendly_error hides raw urlopen / DNS strings on network errors
                toc = bridge.session.get_toc_manager()
                with patch.object(toc, "fetch_and_merge_toc", side_effect=urllib.error.URLError("Name or service not known")):
                    err_res = json.loads(bridge.refresh_toc("syosetu", 10))
                self.assertFalse(err_res["ok"])
                self.assertNotIn("urlopen", err_res["error"].lower())
                self.assertNotIn("Name or service not known", err_res["error"])
                self.assertIn("İnternet bağlantısı", err_res["error"])

                # Gallery refresh also uses _friendly_error
                repo = bridge.session.get_illustration_repository()
                with patch.object(repo, "refresh_arc", side_effect=TimeoutError("timed out")):
                    g_err = json.loads(bridge.refresh_gallery(10))
                self.assertFalse(g_err["ok"])
                self.assertIn("zaman aşımı", g_err["error"].lower())

                # 3. translate_toc_titles refuses while active translation runs
                with bridge._lock:
                    bridge._is_running = True
                try:
                    busy_res = json.loads(bridge.translate_toc_titles("syosetu", 10))
                    self.assertFalse(busy_res["ok"])
                    self.assertEqual(busy_res["code"], "busy")
                finally:
                    with bridge._lock:
                        bridge._is_running = False

                # 4. all_catalog_completed=True does not fabricate chapter_key="1"
                fake_target = MagicMock(
                    active_arc=10,
                    next_chapter_to_translate="",
                    has_local_progress=True,
                    resume_from_arc=10,
                    last_completed_chapter="50",
                    last_worked_chapter="50",
                    resume_incomplete=False,
                    all_catalog_completed=True,
                )
                with patch.object(bridge.session, "get_resume_target", return_value=fake_target):
                    rem = json.loads(bridge.get_resume_summary("syosetu"))
                self.assertTrue(rem["ok"])
                self.assertTrue(rem["resume"]["all_catalog_completed"])
                self.assertEqual(rem["resume"]["chapter_key"], "")

                # 5. upsert_glossary_term skips redundant base clone and handles previous_src rename
                unch = json.loads(bridge.upsert_glossary_term("Witchbeast", "Cadı Canavarı"))
                self.assertTrue(unch["ok"])
                self.assertTrue(unch.get("unchanged"))
                gl_custom = json.loads(bridge.get_glossary_entries("custom", ""))
                self.assertEqual(gl_custom["total"], 0)

                add1 = json.loads(bridge.upsert_glossary_term("オットー", "Otto"))
                self.assertTrue(add1["ok"])
                ren = json.loads(bridge.upsert_glossary_term("オットー・スーウェン", "Otto Suwen", "terms", "オットー"))
                self.assertTrue(ren["ok"])
                gl_after = json.loads(bridge.get_glossary_entries("custom", ""))
                srcs = [it["src"] for it in gl_after["items"]]
                self.assertIn("オットー・スーウェン", srcs)
                self.assertNotIn("オットー", srcs)

                # 6. get_glossary_sync_status uses full "Syosetu Arc" label
                sync_mgr = bridge.session.get_glossary_sync_manager()
                fake_st = MagicMock(
                    countdown_text="Hazır",
                    is_due=False,
                    last_summary={"syosetu_cursor": {"arc": 10, "chapter_key": "50"}},
                )
                with patch.object(sync_mgr, "get_status", return_value=fake_st):
                    st_res = json.loads(bridge.get_glossary_sync_status())
                self.assertTrue(st_res["ok"])
                self.assertIn("Syosetu Arc 10/50", st_res["status"]["detail"])
                self.assertNotIn("Syo Arc", st_res["status"]["detail"])
            finally:
                bridge.close()

    def test_v270_reader_paragraph_edit_bilingual_and_layer_c_defaults(self):
        import os as _os
        orig_cwd = _os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            seed = Path(tmp) / "seed"
            seed.mkdir(parents=True)
            (seed / "glossary.json").write_text('{"characters": {"Subaru": "Subaru"}}', encoding="utf-8")
            (seed / "character_voices.json").write_text('{"characters": []}', encoding="utf-8")
            bridge = EMTBridge(str(root), str(seed))
            try:
                # 1. Layer C default is OFF
                st_snap = json.loads(bridge.get_settings_snapshot())
                self.assertTrue(st_snap["ok"])
                self.assertFalse(st_snap["advanced_quality_mode"])
                self.assertTrue(st_snap["layer_c_pre_speaker"])
                self.assertTrue(st_snap["layer_c_selective_polish"])
                self.assertFalse(st_snap["include_bilingual_epub"])

                # 2. Seed a completed chapter checkpoint
                cp_mgr = bridge.session.checkpoint_manager()
                state = cp_mgr.create_state(
                    chapter_id="arc1_chapter1",
                    paragraphs=["He *sighed* softly.", "「おはよう」"],
                    chapter_title="Test",
                    arc_number=1,
                    source_type="syosetu",
                )
                state.translated_paragraphs = ["Hafifçe *iç çekti*.", '"Günaydın."']
                state.translated_chapter_title = "Bölüm 1: Test"
                state.status = "completed"
                state.text_status = "completed"
                state.title_status = "completed"
                cp_mgr.save(state)

                # 3. Reader includes original_text and show_original
                r_res = json.loads(bridge.get_reader_chapter(state.chapter_id))
                self.assertTrue(r_res["ok"])
                self.assertFalse(r_res["show_original"])
                self.assertEqual(r_res["blocks"][0]["original_text"], "He *sighed* softly.")

                # 4. Paragraph edit validation & persistence
                bad_idx = json.loads(bridge.update_paragraph_translation(state.chapter_id, 99, "Deneme"))
                self.assertFalse(bad_idx["ok"])
                self.assertEqual(bad_idx["code"], "invalid_index")

                empty_txt = json.loads(bridge.update_paragraph_translation(state.chapter_id, 0, "   "))
                self.assertFalse(empty_txt["ok"])
                self.assertEqual(empty_txt["code"], "invalid")

                ok_edit = json.loads(bridge.update_paragraph_translation(state.chapter_id, 0, "Sessizce iç çekti."))
                self.assertTrue(ok_edit["ok"])
                reloaded = cp_mgr.load(state.chapter_id)
                self.assertEqual(reloaded.translated_paragraphs[0], "Sessizce iç çekti.")
                self.assertEqual(reloaded.epub_status, "pending")

                # 5. Busy lock protects edit & retranslate
                with bridge._lock:
                    bridge._is_running = True
                try:
                    b1 = json.loads(bridge.update_paragraph_translation(state.chapter_id, 0, "X"))
                    b2 = json.loads(bridge.retranslate_paragraph(state.chapter_id, 0))
                    self.assertEqual(b1["code"], "busy")
                    self.assertEqual(b2["code"], "busy")
                finally:
                    with bridge._lock:
                        bridge._is_running = False

                # 6. Bilingual EPUB export succeeds and keeps separate filename
                bi_res = json.loads(bridge.export_bilingual_epub(state.chapter_id))
                self.assertTrue(bi_res["ok"])
                self.assertTrue(bi_res["epub_path"].endswith("_Bilingual.epub"))
                self.assertTrue(Path(bi_res["epub_path"]).is_file())
            finally:
                _os.chdir(orig_cwd)
                bridge.close()


if __name__ == "__main__":
    unittest.main()
