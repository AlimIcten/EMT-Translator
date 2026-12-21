"""Offline unit tests for Studio-style smart-model speaker attribution."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from src.checkpoint import CheckpointManager
from src.config import APIKeyEntry, Config, RateLimitConfig
from src.epub_builder import build_epub_from_state
from src.exceptions import TranslationError
from src.rate_limiter import RateLimiter
from src.speaker_tagger import (
    build_smart_speaker_api_manager,
    is_dialogue_paragraph,
    parse_speaker_suggestions,
    tag_chapter_speakers,
)


class SpeakerTaggerTests(unittest.TestCase):
    def test_dialogue_detection_jp_tr_and_wct(self):
        self.assertTrue(is_dialogue_paragraph("「待ってくれ、エミリア！」", "“Bekle beni, Emilia!”"))
        self.assertTrue(is_dialogue_paragraph("「はい」／「いいえ」", "“Evet” / “Hayır”"))
        self.assertFalse(is_dialogue_paragraph("『色欲』の大罪司教は笑った。", "“Şehvet” Başpiskoposu güldü."))
        self.assertTrue(is_dialogue_paragraph('Subaru: "Hold on!"', "“Dur!”"))
        self.assertFalse(is_dialogue_paragraph("スバルは息を呑んだ。", "Subaru nefesini tuttu."))
        self.assertFalse(is_dialogue_paragraph("* * *", "* * *"))

    def test_parse_speaker_suggestions_recovers_truncated_json(self):
        broken = (
            '```json\n'
            '[{"idx": 1, "speaker": "Subaru", "confidence": 0.94, "reason": "Konuşuyor"}, '
            '{"idx": 2, "speaker": "Emilia", "confidence": 0.8'
        )
        parsed = parse_speaker_suggestions(broken)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["idx"], 1)
        self.assertEqual(parsed[0]["speaker"], "Subaru")
        self.assertAlmostEqual(parsed[0]["confidence"], 0.94)

    def test_build_smart_speaker_manager_excludes_lite_and_errors_when_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])],
                models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
                rate_limit=RateLimitConfig(60, 0.0),
            )
            mgr, smart_models = build_smart_speaker_api_manager(cfg, Path(tmp))
            self.assertTrue(smart_models)
            self.assertTrue(all("lite" not in m.lower() for m in smart_models))
            self.assertTrue(all("lite" not in c.model_name.lower() for c in mgr.model_configs))

            # If literally zero smart models exist anywhere, raise instead of falling back to lite
            from unittest.mock import patch
            with patch("src.model_discovery.select_smart_models", return_value=[]):
                with self.assertRaises(TranslationError):
                    build_smart_speaker_api_manager(cfg, Path(tmp))

    def test_tag_chapter_speakers_multi_window_and_epub_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cp = CheckpointManager(str(root / "cp"))
            st = cp.create_state(
                "arc10_chapter1",
                [
                    "スバルは息を呑んだ。",
                    "「待ってくれ、エミリア！」",
                    "「何が起きたの？」",
                ],
                chapter_title="第十章１",
                arc_number=10,
                source_type="syosetu",
            )
            st.translated_chapter_title = "Bölüm 1: Başlangıç"
            st.translated_paragraphs = [
                "Subaru nefesini tuttu.",
                "“Bekle beni, Emilia!”",
                "“Ne oldu?”",
            ]
            st.current_index = 3
            st.title_status = "completed"
            st.text_status = "completed"
            st.status = "completed"
            cp.save(st)

            seen_models = []

            def fake_post(url, _params, _payload, timeout=90.0):
                model = url.split("/models/")[1].split(":")[0]
                seen_models.append(model)
                body = json.dumps([
                    {"idx": 1, "speaker": "Subaru", "confidence": 0.95, "reason": "Önceki anlatım"},
                    {"idx": 2, "speaker": "Emilia", "confidence": 0.91, "reason": "Yanıt"},
                ], ensure_ascii=False)
                return {
                    "candidates": [{"content": {"parts": [{"text": body}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"totalTokenCount": 40},
                }

            cfg = Config(
                api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite", "gemini-4-hydrogen"])],
                models=["gemini-3.5-flash-lite", "gemini-4-hydrogen"],
                rate_limit=RateLimitConfig(120, 0.0),
            )
            res = asyncio.run(
                tag_chapter_speakers(
                    st,
                    config=cfg,
                    checkpoint_manager=cp,
                    rate_limiter=RateLimiter(120, 0.0),
                    data_dir=root,
                    post=fake_post,
                )
            )
            self.assertEqual(res["tagged_count"], 2)
            self.assertEqual(res["dialogue_count"], 2)
            self.assertEqual(seen_models, ["gemini-4-hydrogen"])
            reloaded = cp.load("arc10_chapter1")
            self.assertEqual(reloaded.paragraph_speakers["1"]["speaker"], "Subaru")

            epub_path = build_epub_from_state(reloaded, str(root / "out"), "1", include_speakers=True)
            with zipfile.ZipFile(epub_path) as zf:
                chapter_html = zf.read("OEBPS/chapter_1.xhtml").decode("utf-8")
            self.assertIn('<strong class="speaker-label">Subaru:</strong>', chapter_html)
            self.assertIn('<strong class="speaker-label">Emilia:</strong>', chapter_html)

            epub_no_sp = build_epub_from_state(reloaded, str(root / "out2"), "1", include_speakers=False)
            with zipfile.ZipFile(epub_no_sp) as zf:
                plain_html = zf.read("OEBPS/chapter_1.xhtml").decode("utf-8")
            self.assertNotIn("speaker-label", plain_html)


if __name__ == "__main__":
    unittest.main()
