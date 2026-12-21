"""Offline regression tests for v2.5.0 smart-only persistent AI, title sync/reset, and notification metadata."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.android_bridge import EMTBridge
from src.app_update import DEFAULT_GITHUB_REPO
from src.checkpoint import CheckpointManager
from src.config import APIKeyEntry, Config, OutputConfig, RateLimitConfig, DEFAULT_GEMINI_MODELS
from src.rate_limiter import RateLimiter
from src.toc_manager import TOCManager
from src.translator import create_translator


def _gemini_ok(text: str, tokens: int = 25) -> dict:
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"totalTokenCount": tokens},
    }


class V25ImprovementsTests(unittest.TestCase):
    def test_default_model_order_and_repo_canonical(self):
        self.assertEqual(DEFAULT_GEMINI_MODELS[0], "gemini-4-helium")
        self.assertEqual(DEFAULT_GEMINI_MODELS[1], "gemini-4-hydrogen")
        self.assertEqual(DEFAULT_GITHUB_REPO, "AlimIcten/EMT-Translator")

    def test_toc_translate_missing_titles_uses_smart_model_and_syncs_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cp = CheckpointManager(str(root / "cp"))
            st = cp.create_state(
                "arc10_chapter1",
                ["スバルは笑った。"],
                chapter_title="第十章１",
                arc_number=10,
                source_type="syosetu",
            )
            st.translated_chapter_title = "Bölüm 1: Eski Kötü Başlık"
            st.translated_paragraphs = ["Subaru güldü."]
            st.current_index = 1
            st.title_status = "completed"
            st.text_status = "completed"
            st.epub_status = "completed"
            st.status = "completed"
            cp.save(st)

            toc = TOCManager(root)
            toc.data["syosetu"]["10"] = {
                "1": {"orig": "第十章１『始まりの声』", "tr": "", "url": "https://example/1", "date": ""}
            }
            toc.save()

            seen_models = []

            def fake_post(url, _params, _payload, timeout=45.0):
                seen_models.append(url.split("/models/")[1].split(":")[0])
                return _gemini_ok('[1] "Başlangıcın Sesi"')

            cfg = Config(
                api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite"])],
                models=["gemini-3.5-flash-lite"],
                rate_limit=RateLimitConfig(120, 0.0),
                output=OutputConfig(checkpoint_dir=str(root / "cp"), epub_dir=str(root / "out")),
            )
            cfg.glossary.enabled = False

            with patch("src.config.get_platform_paths", return_value=(root,) * 5), \
                    patch("src.toc_manager._post_json_sync", side_effect=fake_post):
                count = asyncio.run(
                    toc.translate_missing_titles("syosetu", 10, config=cfg, checkpoint_manager=cp)
                )

            self.assertEqual(count, 1)
            self.assertEqual(seen_models, ["gemini-4-helium"])
            self.assertEqual(
                toc.data["syosetu"]["10"]["1"]["title_model"],
                "gemini-4-helium",
            )
            reloaded = cp.load_chapter(10, "1", source="syosetu")
            self.assertEqual(reloaded.translated_chapter_title, "Bölüm 1: Başlangıcın Sesi")
            self.assertEqual(reloaded.translated_paragraphs, ["Subaru güldü."])
            self.assertEqual(reloaded.epub_status, "pending")

    def test_toc_reset_titles_modes_preserve_catalog_and_chapter_texts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            toc = TOCManager(root)
            toc.data["syosetu"]["10"] = {
                "1": {"orig": "一", "tr": "Bölüm 1: Eski", "url": "https://example/1", "date": "2026"},
                "2": {"orig": "二", "tr": "Bölüm 2: Zeki", "title_model": "gemini-4-helium", "url": "https://example/2", "date": "2026"},
            }
            toc.data["syosetu"]["9"] = {
                "1": {"orig": "九一", "tr": "Bölüm 1: Dokuz", "title_model": "gemini-3.5-flash-lite", "url": "https://example/9", "date": ""},
            }
            toc.save()

            cleared_legacy = toc.reset_translated_titles(legacy_only=True)
            self.assertEqual(cleared_legacy, 2)
            self.assertEqual(toc.data["syosetu"]["10"]["1"]["tr"], "")
            self.assertEqual(toc.data["syosetu"]["10"]["1"]["url"], "https://example/1")
            self.assertEqual(toc.data["syosetu"]["10"]["2"]["tr"], "Bölüm 2: Zeki")
            self.assertEqual(toc.data["syosetu"]["9"]["1"]["tr"], "")

            cleared_all = toc.reset_translated_titles()
            self.assertEqual(cleared_all, 1)
            self.assertEqual(toc.data["syosetu"]["10"]["2"]["tr"], "")
            self.assertNotIn("title_model", toc.data["syosetu"]["10"]["2"])

    def test_create_translator_uses_smart_model_for_title_but_keeps_lite_for_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(
                api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite"])],
                models=["gemini-3.5-flash-lite"],
                rate_limit=RateLimitConfig(120, 0.0),
            )
            cfg.glossary.enabled = False
            calls = []

            def fake_post(url, _params, _payload, timeout=90.0):
                model = url.split("/models/")[1].split(":")[0]
                calls.append(model)
                if len(calls) == 1:
                    return _gemini_ok("Yeniden Doğuş")
                return _gemini_ok("[1] Merhaba dünya.")

            with patch("src.config.get_platform_paths", return_value=(root,) * 5), \
                    patch("src.rate_limiter._rate_limiter", None):
                tr = create_translator(cfg)
                tr.client.post = fake_post
                tr._smart_client.post = fake_post
                title = asyncio.run(tr.translate_title("Chapter 1: Rebirth", "wct", chapter_key="1"))
                body = asyncio.run(tr._translate_chunk([(0, "Hello world.")], "wct"))

            self.assertEqual(title, "Bölüm 1: Yeniden Doğuş")
            self.assertEqual(tr.last_title_model, "gemini-4-helium")
            self.assertEqual(calls[0], "gemini-4-helium")
            self.assertEqual(calls[1], "gemini-3.5-flash-lite")
            self.assertEqual(body[0][1].model_used, "gemini-3.5-flash-lite")

    def test_bridge_seed_migration_bootstrap_interval_and_readable_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seed"
            data = root / "data"
            seed.mkdir()
            data.mkdir()
            toc_path = data / "chapter_titles_cache.json"
            toc_path.write_text(json.dumps({
                "_chapter_identity_version": 2,
                "arc_titles": {},
                "wct": {},
                "syosetu": {
                    "10": {
                        "1": {"orig": "一", "tr": "Bölüm 1: Eski", "url": "https://example/1", "date": ""},
                        "2": {"orig": "二", "tr": "Bölüm 2: Zeki", "title_model": "gemini-4-helium", "url": "https://example/2", "date": ""},
                    }
                },
                "catalogs": {},
            }), encoding="utf-8")
            (data / "user_settings.json").write_text(
                json.dumps({"update_check_interval_hours": 12}), encoding="utf-8"
            )

            bridge = EMTBridge(str(data), str(seed))
            self.assertTrue((data / ".toc_smart_titles_v1").is_file())
            reloaded = json.loads(toc_path.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["syosetu"]["10"]["1"]["tr"], "")
            self.assertEqual(reloaded["syosetu"]["10"]["2"]["tr"], "Bölüm 2: Zeki")

            boot = json.loads(bridge.get_bootstrap_state())
            self.assertTrue(boot["ok"])
            self.assertEqual(boot["update_check_interval_hours"], 12)

            settings = json.loads(bridge.get_settings_snapshot())
            self.assertTrue(settings["ok"])
            self.assertEqual(settings["model_rpms"]["gemini-4-helium"], 5)
            self.assertEqual(settings["model_rpms"]["gemini-3.5-flash-lite"], 15)

            reset_res = json.loads(bridge.reset_toc_titles("syosetu", 10, False))
            self.assertTrue(reset_res["ok"])
            self.assertEqual(reset_res["cleared"], 1)

            fake_check = SimpleNamespace(
                has_new_wct=False,
                has_new_syosetu=False,
                pending_count=0,
                wct_latest="0",
                syosetu_latest="78",
                wct_arc=0,
                syosetu_arc=10,
                arc_number=10,
                notification_title="",
                notification_body="",
                catalog_warnings=("wct",),
            )
            with patch.object(bridge.session, "check_for_new_chapters", return_value=fake_check):
                chk = json.loads(bridge.check_new_chapters_now())
            self.assertTrue(chk["ok"])
            self.assertIn("Syosetu güncel (Arc 10 Blm 78)", chk["summary"])
            self.assertIn("WCT kaynağına erişilemedi", chk["summary"])

    def test_audit_and_glossary_sync_and_pipeline_title_sync_use_smart_model(self):
        from src.glossary_sync import GlossarySyncManager
        from src.glossary import Glossary
        from src.pipeline import TranslationPipeline
        from src.scraper import Chapter

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(
                api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite"])],
                models=["gemini-3.5-flash-lite"],
                rate_limit=RateLimitConfig(120, 0.0),
                output=OutputConfig(checkpoint_dir=str(root / "cp"), epub_dir=str(root / "out")),
            )
            cfg.glossary.enabled = False

            # 1. Pipeline reuses smart TOC title without extra title API call
            toc = TOCManager(root)
            toc.set_translated_title(
                "syosetu", 10, "5", "Bölüm 5: Akıllı Başlık",
                original_title="第五話", title_model="gemini-4-helium",
            )
            fake_chapter = Chapter(
                index=5,
                title="第五話",
                arc_title="第十章",
                arc_number=10,
                paragraphs=["スバルは歩いた。"],
                url="https://example/5",
                source_type="syosetu",
            )
            with patch("src.config.get_platform_paths", return_value=(root,) * 5), \
                    patch("src.rate_limiter._rate_limiter", None):
                pipe = TranslationPipeline(cfg)
                pipe.arc_manager.set_translated_title(10, "Arc 10: Aslan Kralın Ülkesi")
                pipe._fetch_from_source = lambda **kw: asyncio.sleep(0, result=fake_chapter)
                pipe.translator = create_translator(cfg)

                async def fail_title(*_a, **_kw):
                    raise AssertionError("translate_title should not be called when smart TOC title exists")

                async def fake_batch(paras, on_progress=None, source_type="syosetu", on_chunk_done=None, cancel_event=None):
                    from src.translator import TranslationResult
                    res = TranslationResult(paras[0], "Subaru yürüdü.", 10, 0.1, "gemini-3.5-flash-lite")
                    if on_chunk_done:
                        on_chunk_done([(0, res)])
                    return [res]

                async def noop_glossary(*_a, **_kw):
                    return []

                pipe.translator.translate_title = fail_title
                pipe.translator.translate_batch = fake_batch
                pipe.translator.pre_scan_chapter_terms = noop_glossary
                pipe.translator.extract_new_glossary_terms = noop_glossary
                ok = asyncio.run(pipe.translate_chapter(chapter_index=5, relative_index="5", arc_number=10, source="syosetu"))
            self.assertTrue(ok)
            saved = pipe.checkpoint.load_chapter(10, "5", source="syosetu")
            self.assertEqual(saved.translated_chapter_title, "Bölüm 5: Akıllı Başlık")

            # 2. GlossarySyncManager._run_ai_vetting uses smart model manager
            captured_models = []

            class DummyClient:
                def __init__(self, api_mgr, _lim):
                    captured_models.extend([c.model_name for c in api_mgr.model_configs])

                async def generate(self, key_cfg, _payload, **_kw):
                    return _gemini_ok("[]")

            gl_path = root / "glossary.json"
            gl_path.write_text('{"terms": {}}', encoding="utf-8")
            gl = Glossary(str(gl_path), user_dir=root, lazy_patterns=True)
            session = SimpleNamespace(
                paths=(root,) * 5,
                logger=pipe.logger,
                rate_limiter=RateLimiter(120, 0.0),
                post_json=None,
            )
            sync_mgr = GlossarySyncManager(session, gemini_client_factory=lambda mgr, lim: DummyClient(mgr, lim))
            asyncio.run(
                sync_mgr._run_ai_vetting(
                    ai_items=[{"src": "TestTerm", "tr": "TestTerim"}],
                    cfg=cfg,
                    glossary=gl,
                    cancel_event=None,
                )
            )
            self.assertTrue(captured_models)
            self.assertEqual(captured_models[0], "gemini-4-helium")
            self.assertTrue(all("lite" not in m.lower() for m in captured_models))

            # 3. EMTBridge.audit_user_glossary uses smart model manager
            bridge = EMTBridge(str(root), str(root / "empty_seed"))
            bridge_gl = bridge.session.get_glossary(path=str(gl_path), lazy_patterns=True)
            bridge_gl.add_user_terms([("Feathered Mole", "Kanatlı Köstebek")], strict_auto=False)
            seen_audit_models = []

            def audit_post(url, _params, _payload, timeout=90.0):
                seen_audit_models.append(url.split("/models/")[1].split(":")[0])
                return _gemini_ok("[]")

            with patch.object(bridge.session, "get_config", return_value=cfg), \
                    patch.object(bridge.session, "post_json", side_effect=audit_post):
                res = json.loads(bridge.audit_user_glossary())
            self.assertTrue(res["ok"])
            self.assertTrue(seen_audit_models)
            self.assertEqual(seen_audit_models[0], "gemini-4-helium")

            # 4. pre_scan_chapter_terms & extract_new_glossary_terms use smart model manager
            term_models = []

            def term_post(url, _params, _payload, timeout=90.0):
                term_models.append(url.split("/models/")[1].split(":")[0])
                return _gemini_ok("[]")

            with patch("src.config.get_platform_paths", return_value=(root,) * 5), \
                    patch("src.rate_limiter._rate_limiter", None):
                tr_cfg = Config(
                    api_keys=[APIKeyEntry("k1", ["gemini-3.5-flash-lite"])],
                    models=["gemini-3.5-flash-lite"],
                    rate_limit=RateLimitConfig(120, 0.0),
                )
                tr_cfg.glossary.enabled = True
                tr_cfg.glossary.path = str(gl_path)
                tr = create_translator(tr_cfg)
                tr._smart_client.post = term_post
                tr.client.post = term_post
                sample_en = [
                    "Aldebaran spoke calmly.",
                    "Aldebaran raised his sword.",
                    "Aldebaran stepped back.",
                    "Valgren roared loudly.",
                    "Valgren struck the wall.",
                    "Valgren vanished.",
                ]
                asyncio.run(tr.pre_scan_chapter_terms(sample_en, source_type="wct"))
                asyncio.run(tr.extract_new_glossary_terms(sample_en, ["x"] * len(sample_en), source_type="wct"))
            self.assertTrue(term_models)
            self.assertTrue(all(m == "gemini-4-helium" for m in term_models))


if __name__ == "__main__":
    unittest.main()
