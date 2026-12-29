"""Offline unit tests for translation quality upgrades (Faz 1 & Faz 2)."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from src.api_manager import APIKeyManager, APIKeySlot
from src.character_voices import (
    build_character_relation_context,
    build_character_voice_context,
    extract_mentioned_character_names,
)
from src.checkpoint import TranslationState
from src.epub_builder import EPUBBuilder, build_epub_from_state, get_epub_path
from src.rate_limiter import RateLimiter
from src.speaker_tagger import tag_source_speakers
from src.translation_qa import (
    find_translation_issue,
    has_broken_wct_dialogue_format,
    has_glossary_mismatch,
    has_partial_english_leak,
    is_excessively_expanded_or_repetitive,
    is_severely_truncated,
    normalize_turkish_punctuation,
    sanitize_short_english_leaks,
    strip_prompt_artifacts,
    verify_polished_line,
)
from src.scraper import (
    _extract_syosetu_paragraph_text,
    _extract_wct_paragraph_text,
    format_fixed_turkish_title,
    strip_raw_title_prefix,
)
from bs4 import BeautifulSoup
from src.translator import GeminiTranslator


class TranslationQualityUnitTests(unittest.TestCase):
    def test_character_voice_context_injects_only_mentioned_characters(self):
        ctx = build_character_voice_context("Beatrice sighed while Vincent watched silently.")
        self.assertIn("Beatrice:", ctx)
        self.assertIn("Vincent/Abel:", ctx)
        self.assertNotIn("Garfiel:", ctx)
        self.assertNotIn("Roswaal:", ctx)
        self.assertEqual(build_character_voice_context("Rüzgar sessizce esti."), "")

    def test_zero_quota_qa_detects_english_leak_and_truncation_without_false_positives(self):
        self.assertTrue(
            has_partial_english_leak(
                "He could not believe that they were still standing there without saying anything.",
                "Buna inanamıyordu because they were still standing there without saying anything.",
                "wct",
            )
        )
        self.assertFalse(
            has_partial_english_leak(
                "Subaru, Emilia, Beatrice, Garfiel, Otto and Vincent entered the hall.",
                "Subaru, Emilia, Beatrice, Garfiel, Otto ve Vincent salona girdi.",
                "wct",
            )
        )
        long_src = "A" * 240
        self.assertTrue(is_severely_truncated(long_src, "Kısa özet.", "wct"))
        self.assertEqual(find_translation_issue(long_src, "Kısa özet.", "wct"), "truncated_or_summarized")
        self.assertIsNone(
            find_translation_issue(
                "Subaru stepped forward.",
                "Subaru öne doğru bir adım attı.",
                "wct",
            )
        )

    def test_smart_chunking_respects_scene_breaks_and_dialogue(self):
        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0))
        paragraphs = [
            "Anlatı paragrafı 1",
            "* * *",
            "Anlatı paragrafı 2",
            "Anlatı paragrafı 3",
        ]
        chunks, seps = tr._build_smart_chunks(paragraphs, chunk_size=10)
        self.assertEqual(len(seps), 1)
        self.assertEqual(seps[0][0], 1)
        self.assertEqual(len(chunks), 2)
        self.assertEqual([i for i, _ in chunks[0]], [0])
        self.assertEqual([i for i, _ in chunks[1]], [2, 3])

    def test_sliding_context_carries_same_scene_and_resets_on_scene_break(self):
        same_scene_prompts = []

        def fake_same_scene(url, headers, payload, timeout=60.0):
            text = payload["contents"][0]["parts"][0]["text"]
            same_scene_prompts.append(text)
            if "İlk paragraf" in text:
                out = "[1] Subaru kararlılıkla öne çıktı.\n[2] Beatrice ona bakarak uzun uzun iç çekti ve bekledi."
            else:
                out = "[1] Emilia sessizce başını salladı."
            return {
                "candidates": [{"content": {"parts": [{"text": out}]}}],
                "usageMetadata": {"totalTokenCount": 50},
            }

        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_same_scene)
        same_scene_paras = [
            "İlk paragraf: Subaru stepped forward.",
            "İkinci paragraf: Beatrice sighed deeply and waited for him.",
            "Üçüncü paragraf: Emilia nodded quietly.",
        ]
        results = asyncio.run(tr.translate_batch(same_scene_paras, source_type="wct", chunk_size=2, max_chars=500))
        self.assertEqual(len(same_scene_prompts), 2)
        self.assertNotIn("REFERANS BAĞLAM", same_scene_prompts[0])
        self.assertIn("REFERANS BAĞLAM", same_scene_prompts[1])
        self.assertIn("Beatrice ona bakarak", same_scene_prompts[1])
        self.assertEqual(results[0].translated, "Subaru kararlılıkla öne çıktı.")

        scene_break_prompts = []

        def fake_break(url, headers, payload, timeout=60.0):
            text = payload["contents"][0]["parts"][0]["text"]
            scene_break_prompts.append(text)
            if "İlk paragraf" in text:
                out = "[1] Subaru kararlılıkla öne çıktı."
            else:
                out = "[1] Uzakta soğuk bir rüzgar esti."
            return {
                "candidates": [{"content": {"parts": [{"text": out}]}}],
                "usageMetadata": {"totalTokenCount": 30},
            }

        tr2 = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_break)
        break_paras = [
            "İlk paragraf: Subaru stepped forward.",
            "* * *",
            "Yeni sahne: A cold wind blew afar.",
        ]
        asyncio.run(tr2.translate_batch(break_paras, source_type="wct"))
        self.assertEqual(len(scene_break_prompts), 2)
        self.assertNotIn("REFERANS BAĞLAM", scene_break_prompts[0])
        self.assertNotIn("REFERANS BAĞLAM", scene_break_prompts[1])

    def test_pre_scan_chapter_terms_skips_when_no_frequent_unknowns_and_locks_when_present(self):
        calls = []

        def fake_post(url, headers, payload, timeout=60.0):
            calls.append(payload)
            body = json.dumps({"terms": [{"src": "Zarestia", "tr": "Zarestia"}, {"src": "Kararagi", "tr": "Kararagi"}]})
            return {"candidates": [{"content": {"parts": [{"text": body}]}}]}

        with tempfile.TemporaryDirectory() as tmp:
            from src.glossary import Glossary
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text('{"terms": {"Subaru": "Subaru"}}', encoding="utf-8")
            glossary = Glossary(str(gpath), user_dir=Path(tmp))
            mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
            tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), glossary=glossary, post=fake_post)

            added_empty = asyncio.run(tr.pre_scan_chapter_terms(["Subaru walked alone."], source_type="wct"))
            self.assertEqual(added_empty, [])
            self.assertEqual(len(calls), 0)

            paras = [
                "Zarestia flew above Kararagi.",
                "Zarestia watched Kararagi calmly.",
                "Zarestia smiled over Kararagi again.",
            ]
            added = asyncio.run(tr.pre_scan_chapter_terms(paras, source_type="wct"))
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(added), 2)
            self.assertTrue(glossary.has_term("Zarestia"))
            self.assertTrue(glossary.has_term("Kararagi"))

    def test_syosetu_english_dialogue_leak_preserves_intentional_english_and_interjections(self):
        # Unintended English opener on pure Japanese dialogue is caught
        self.assertTrue(
            has_partial_english_leak(
                "「そうよね！　一回失敗したことを何回やっても無駄よね。」",
                '"That’s right! Zaten bir kez çuvalladığın şeyi defalarca yapsan da sonuç aynı olur."',
                "syosetu",
            )
        )
        self.assertEqual(
            find_translation_issue("「そうね！」", '"That\'s right! Tam da on ikiden!"', "syosetu"),
            "partial_english_leak",
        )
        # Interjections like Tch / Tsk are allowed
        self.assertFalse(has_partial_english_leak("「――っ」", '"—Tch."', "syosetu"))
        self.assertFalse(has_partial_english_leak("「ちっ」", '"Tsk, yine olmadı."', "syosetu"))
        # Intentional English written in the Japanese original (Latin or Katakana) is preserved
        self.assertFalse(
            has_partial_english_leak(
                "「ザッツライト！　まさにその通りさ！」",
                '"That\'s right! Tam olarak öyle!"',
                "syosetu",
            )
        )
        self.assertFalse(
            has_partial_english_leak(
                "「That's right! まさにその通りさ！」",
                '"That\'s right! Tam olarak öyle!"',
                "syosetu",
            )
        )
        self.assertEqual(
            sanitize_short_english_leaks(
                "「そうね！」",
                '"That\'s right! Tam da on ikiden!"',
                "syosetu",
            ),
            '"Aynen öyle! Tam da on ikiden!"',
        )

    def test_stubborn_english_leak_receives_retry_hint_and_never_stalls_chunk(self):
        seen_prompts = []

        def fake_post(url, headers, payload, timeout=60.0):
            seen_prompts.append(payload["contents"][0]["parts"][0]["text"])
            # Model stubbornly repeats "That's right!" on every attempt
            out = '[1] "That\'s right! Tam da on ikiden!"'
            return {
                "candidates": [{"content": {"parts": [{"text": out}]}}],
                "usageMetadata": {"totalTokenCount": 40},
            }

        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_post)
        results = asyncio.run(tr.translate_batch(["「そうね！　それが大正解！」"], source_type="syosetu"))
        self.assertEqual(len(seen_prompts), 3)
        self.assertIn("ÖNEMLİ DÜZELTME", seen_prompts[1])
        self.assertEqual(results[0].translated, '"Aynen öyle! Tam da on ikiden!"')

    def test_turkish_punctuation_normalization_cleans_jp_quotes_and_dashes(self):
        self.assertEqual(
            normalize_turkish_punctuation("「Karar kriterlerinin açıklanmasıdır.」"),
            '"Karar kriterlerinin açıklanmasıdır."',
        )
        self.assertEqual(
            normalize_turkish_punctuation("――Evet, durumu gizli tutmuştum."),
            "—Evet, durumu gizli tutmuştum.",
        )
        self.assertEqual(
            normalize_turkish_punctuation("Arbalest――'in o eski hali"),
            "Arbalest'in o eski hali",
        )
        self.assertEqual(normalize_turkish_punctuation("* * *"), "* * *")

    def test_nested_japanese_title_brackets_peel_cleanly_without_stray_quote(self):
        self.assertEqual(
            strip_raw_title_prefix("第十章４３　『『割り物』クラリッサ』"),
            "『割り物』クラリッサ",
        )
        self.assertEqual(
            strip_raw_title_prefix("第十章４１　『君の価値は』"),
            "君の価値は",
        )
        formatted = format_fixed_turkish_title("43", 'Karışık İçecekler』Clarissa')
        self.assertNotIn("』", formatted)
        self.assertEqual(formatted, "Bölüm 43: Karışık İçecekler Clarissa")
        balanced = format_fixed_turkish_title("43", '"Kırılgan" Clarissa')
        self.assertEqual(balanced, 'Bölüm 43: "Kırılgan" Clarissa')

    def test_syosetu_ruby_smart_extraction(self):
        soup = BeautifulSoup(
            "<p><ruby>死に戻り<rp>(</rp><rt>しにもどり</rt><rp>)</rp></ruby>と"
            "<ruby>魔女<rt>サテラ</rt></ruby>と"
            "<ruby>強調<rt>・・・</rt></ruby>と"
            "<ruby>空<rt></rt></ruby>と"
            "<ruby>魔女<rt>魔女</rt></ruby></p>",
            "html.parser",
        )
        self.assertEqual(
            _extract_syosetu_paragraph_text(soup.find("p")),
            "死に戻りと魔女（サテラ）と強調と空と魔女",
        )

    def test_wct_italic_extraction_preserves_emphasis_and_outer_spaces(self):
        soup = BeautifulSoup(
            "<p>He thought <em>no way </em>and <i>ran</i> fast. <em> </em> <em>* * *</em></p>",
            "html.parser",
        )
        self.assertEqual(
            _extract_wct_paragraph_text(soup.find("p")),
            "He thought *no way* and *ran* fast. * * *",
        )

    def test_prompt_caching_keeps_system_instruction_static_and_moves_dynamic_blocks_to_user(self):
        seen_sys = []
        seen_user = []

        def fake_post(url, headers, payload, timeout=60.0):
            seen_sys.append(payload["systemInstruction"]["parts"][0]["text"])
            seen_user.append(payload["contents"][0]["parts"][0]["text"])
            if "Beatrice called Subaru." in payload["contents"][0]["parts"][0]["text"]:
                out = "[1] Beatrice, Subaru'ya seslendi."
            else:
                out = "[1] Garfiel, Yang Kılıcı'nı çekti."
            return {
                "candidates": [{"content": {"parts": [{"text": out}]}}],
                "usageMetadata": {"totalTokenCount": 30},
            }

        with tempfile.TemporaryDirectory() as tmp:
            from src.glossary import Glossary
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text(
                '{"characters": {"Beatrice": "Beatrice", "Subaru": "Subaru"}, "terms": {"Yang Sword": "Yang Kılıcı"}}',
                encoding="utf-8",
            )
            glossary = Glossary(str(gpath), user_dir=Path(tmp))
            mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
            tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), glossary=glossary, post=fake_post)
            asyncio.run(tr.translate_batch(["Beatrice called Subaru.", "Garfiel drew the Yang Sword."], source_type="wct", chunk_size=1, max_chars=500))
            self.assertEqual(len(seen_sys), 2)
            # Identical static system prompt prefix for caching
            self.assertEqual(seen_sys[0], seen_sys[1])
            self.assertNotIn("[Terimler:", seen_sys[0])
            self.assertNotIn("KARAKTER KONUŞMA", seen_sys[0])
            # Dynamic blocks live in user message
            self.assertIn("KARAKTER KONUŞMA", seen_user[0])
            self.assertIn("KARAKTER HİTAP İLİŞKİLERİ", seen_user[0])
            self.assertIn("[Terimler:", seen_user[1])

    def test_glossary_exclude_terms_and_extract_safe_terms(self):
        with tempfile.TemporaryDirectory() as tmp:
            from src.glossary import Glossary
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text(
                '{"characters": {"スバル": "Subaru"}, "terms": {"白羊": "Beyaz Koç"}}',
                encoding="utf-8",
            )
            gl = Glossary(str(gpath), user_dir=Path(tmp))
            safe = gl.extract_matched_safe_terms("スバルと白羊")
            self.assertEqual(safe, [("スバル", "Subaru")])
            ctx_excluded = gl.get_compact_context("スバルと白羊", exclude_terms={"スバル"})
            self.assertNotIn("スバル=", ctx_excluded)
            self.assertIn("白羊=Beyaz Koç", ctx_excluded)

    def test_active_scene_cast_and_pair_relations(self):
        names = extract_mentioned_character_names("Beatrice spoke softly to Subaru.")
        self.assertIn("Beatrice", names)
        self.assertIn("Subaru", names)
        voice_fb = build_character_voice_context("Kapı sessizce açıldı.", fallback_names=["Beatrice"])
        self.assertIn("Beatrice", voice_fb)
        rel_hit = build_character_relation_context(["Rem", "Subaru"])
        self.assertIn("Subaru-kun", rel_hit)
        self.assertEqual(build_character_relation_context(["Rem"]), "")

    def test_partial_retry_includes_neighbor_context_and_new_qa_guards(self):
        self.assertTrue(
            is_excessively_expanded_or_repetitive(
                "He nodded.",
                "Başını salladı ve tekrar başını salladı. Başını salladı ve tekrar başını salladı. Başını salladı ve tekrar başını salladı.",
                "wct",
            )
        )
        self.assertTrue(
            is_excessively_expanded_or_repetitive("Short line here for testing expansion bounds.", "A" * 600, "wct")
        )
        self.assertTrue(
            has_broken_wct_dialogue_format("Subaru: [Wait a second!]", "Subaru bir saniye bekle diye bağırdı.", "wct")
        )
        self.assertFalse(
            has_broken_wct_dialogue_format("Subaru: [Wait a second!]", 'Subaru: "Bir saniye bekle!"', "wct")
        )
        # Turkish consonant softening tolerance on glossary mismatch
        self.assertFalse(
            has_glossary_mismatch("Yang Sword flashed.", "Yang Kılıcı parladı.", [("Yang Sword", "Yang Kılıç")])
        )
        self.assertTrue(
            has_glossary_mismatch("Yang Sword flashed.", "Parlak kılıç parladı.", [("Yang Sword", "Yang Kılıcı")])
        )

        # Partial retry neighbor context verification
        prompts = []
        calls = {"n": 0}

        def fake_retry(url, headers, payload, timeout=60.0):
            calls["n"] += 1
            prompts.append(payload["contents"][0]["parts"][0]["text"])
            if calls["n"] == 1:
                out = "[1] Birinci satır düzgün çevrildi.\n[2] \n[3] Üçüncü satır düzgün çevrildi."
            else:
                out = "[2] İkinci satır şimdi düzgün çevrildi."
            return {"candidates": [{"content": {"parts": [{"text": out}]}}]}

        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_retry)
        res = asyncio.run(tr.translate_batch(["One.", "Two.", "Three."], source_type="wct"))
        self.assertEqual(len(prompts), 2)
        self.assertIn("KABUL EDİLEN KOMŞU SATIRLAR", prompts[1])
        self.assertIn("(Satır 1): Birinci satır düzgün çevrildi.", prompts[1])
        self.assertEqual(res[1].translated, "İkinci satır şimdi düzgün çevrildi.")

    def test_checkpoint_summary_defaults_and_epub_italic_bilingual(self):
        state = TranslationState.from_dict({
            "chapter_id": "arc1_chapter1",
            "original_paragraphs": ["He *thought* deeply.", "「ありがとう」"],
            "translated_paragraphs": ["Derin *düşündü*.", '"Teşekkürler."'],
            "status": "completed",
            "chapter_relations": 123,  # invalid type should safely normalize
            "chapter_summary": None,   # invalid type should safely normalize
        })
        self.assertEqual(state.chapter_summary, "")
        self.assertEqual(state.chapter_relations, [])
        self.assertEqual(state.schema_version, 4)

        with tempfile.TemporaryDirectory() as tmp:
            import zipfile
            epub_path = build_epub_from_state(state, output_dir=tmp, relative_chapter_number="1", bilingual=True)
            self.assertTrue(epub_path.endswith("_Bilingual.epub"))
            with zipfile.ZipFile(epub_path, "r") as zf:
                ch_html = zf.read("OEBPS/chapter_1.xhtml").decode("utf-8")
                self.assertIn("<em>düşündü</em>", ch_html)
                self.assertIn('class="original-text"', ch_html)
                self.assertIn("<em>thought</em>", ch_html)

    def test_layer_c_polish_guardrails_and_zero_extra_call_when_disabled(self):
        self.assertEqual(strip_prompt_artifacts("(Konuşan: Beatrice) TASLAK: Merhaba."), "Merhaba.")
        # Reversion to original English is rejected
        kept, ok = verify_polished_line(
            "He stepped quietly into the dark room.",
            "Karanlık odaya sessizce adım attı.",
            "He stepped quietly into the dark room.",
            "wct",
        )
        self.assertFalse(ok)
        self.assertEqual(kept, "Karanlık odaya sessizce adım attı.")
        # >45% drift is rejected
        kept2, ok2 = verify_polished_line(
            "Subaru walked down the long hallway alone.",
            "Subaru uzun koridorda tek başına yavaşça yürümeye devam etti.",
            "Subaru yürüdü.",
            "wct",
        )
        self.assertFalse(ok2)
        self.assertEqual(kept2, "Subaru uzun koridorda tek başına yavaşça yürümeye devam etti.")
        # Clean faithful polish is accepted
        kept3, ok3 = verify_polished_line(
            "Subaru walked down the long hallway alone.",
            "O, uzun koridorda tek başına yürümeye devam etti.",
            "Uzun koridorda tek başına yürümeye devam etti.",
            "wct",
        )
        self.assertTrue(ok3)
        self.assertEqual(kept3, "Uzun koridorda tek başına yürümeye devam etti.")

        calls = {"n": 0}

        def fake_polish_flow(url, headers, payload, timeout=60.0):
            calls["n"] += 1
            prompt = payload["contents"][0]["parts"][0]["text"]
            if "TASLAK:" in prompt:
                return {"candidates": [{"content": {"parts": [{"text": "[1] \"Karanlıkta bekledi.\""}]}}]}
            return {"candidates": [{"content": {"parts": [{"text": "[1] \"O, karanlıkta bekledi.\""}]}}]}

        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_polish_flow)
        # polish_mode=False -> 1 call only
        asyncio.run(tr.translate_batch(['"He waited in the dark."'], source_type="wct", polish_mode=False))
        self.assertEqual(calls["n"], 1)
        # polish_mode=True on dialogue-heavy chunk -> 2 calls (draft + polish)
        res_p = asyncio.run(
            tr.translate_batch(
                ['"He waited in the dark."'],
                source_type="wct",
                speaker_hints={0: "Subaru"},
                polish_mode=True,
            )
        )
        self.assertEqual(calls["n"], 3)
        self.assertEqual(res_p[0].translated, '"Karanlıkta bekledi."')

    def test_layer_c_polish_failure_preserves_pass1_and_retranslate_single(self):
        def fake_fail_polish(url, headers, payload, timeout=60.0):
            prompt = payload["contents"][0]["parts"][0]["text"]
            if "TASLAK:" in prompt:
                raise RuntimeError("transient polish failure")
            return {"candidates": [{"content": {"parts": [{"text": '[1] "Sorun yok."'}]}}]}

        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        tr = GeminiTranslator(api_manager=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_fail_polish)
        res = asyncio.run(tr.translate_batch(['"No problem."'], source_type="wct", polish_mode=True))
        self.assertEqual(res[0].translated, '"Sorun yok."')

        single = asyncio.run(
            tr.retranslate_single_paragraph(
                "「問題ない」",
                source_type="syosetu",
                before_context=["Subaru güldü."],
                after_context=["Beatrice başını salladı."],
                speaker_hint="Subaru",
            )
        )
        self.assertEqual(single.translated, '"Sorun yok."')

    def test_tag_source_speakers_on_raw_dialogue(self):
        from src.checkpoint import CheckpointManager

        def fake_tagger(url, headers, payload, timeout=60.0):
            arr = json.dumps([{"idx": 1, "speaker": "Beatrice", "confidence": 0.91, "reason": "kashira"}])
            return {"candidates": [{"content": {"parts": [{"text": arr}]}}]}

        with tempfile.TemporaryDirectory() as tmp:
            cp = CheckpointManager(tmp)
            st = cp.create_state(
                chapter_id="arc1_chapter1",
                paragraphs=["ベアトリスが呟いた。", "「仕方ないかしら」"],
                arc_number=1,
                source_type="syosetu",
            )
            cp.save(st)
            from types import SimpleNamespace
            cfg = SimpleNamespace(
                api_keys=[SimpleNamespace(key="k1", models=["gemini-4-helium"], daily_limit=100)],
                models=["gemini-4-helium"],
                ai_provider="gemini",
            )
            out = asyncio.run(
                tag_source_speakers(
                    st,
                    config=cfg,
                    checkpoint_manager=cp,
                    rate_limiter=RateLimiter(rpm=600, min_delay=0.0),
                    data_dir=Path(tmp),
                    post=fake_tagger,
                )
            )
            self.assertEqual(out["tagged_count"], 1)
            self.assertEqual(st.paragraph_speakers["1"]["speaker"], "Beatrice")


if __name__ == "__main__":
    unittest.main()
