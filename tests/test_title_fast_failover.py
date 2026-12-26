"""Tests for fast thinking config, tighter timeouts, and bounded 503 cooldown waits on titles."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.api_manager import APIKeyManager, APIKeySlot
from src.config import APIKeyEntry, Config, GlossaryConfig, RateLimitConfig
from src.exceptions import APIHTTPError, ModelCooldownError, TranslationError
from src.rate_limiter import RateLimiter
from src.toc_manager import TOCManager
from src.translator import GeminiTranslator


def _ok_resp(text: str):
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"totalTokenCount": 42},
    }


class TitleFastFailoverTests(unittest.TestCase):
    def test_toc_translate_missing_titles_uses_minimal_thinking_and_35s_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            toc = TOCManager(cache_dir=root)
            toc.data["wct"] = {"10": {"1": {"orig": "Chapter 1: Friends", "tr": "", "url": "https://example.org/1"}}}
            toc.save()
            cfg = Config(
                api_keys=[APIKeyEntry("key0", ["gemini-4-helium"])],
                glossary=GlossaryConfig(enabled=False),
                rate_limit=RateLimitConfig(rpm=60, delay_between_requests=0),
            )
            captured = {}

            def fake_post(url, params, payload, timeout=90.0):
                captured["payload"] = payload
                captured["timeout"] = timeout
                return _ok_resp("[1] Arkadaşlar")

            with patch("src.toc_manager._post_json_sync", side_effect=fake_post), \
                    patch("src.config.get_platform_paths", return_value=(root,) * 5):
                count = asyncio.run(toc.translate_missing_titles("wct", 10, cfg))

            self.assertEqual(count, 1)
            self.assertEqual(captured["timeout"], 35.0)
            self.assertEqual(
                captured["payload"]["generationConfig"]["thinkingConfig"],
                {"thinkingLevel": "MINIMAL"},
            )

    def test_translator_translate_title_uses_fast_thinking_512_tokens_and_30s_timeout(self):
        for configured_level, expected in (("low", {"thinkingLevel": "MINIMAL"}), ("off", {"thinkingLevel": "OFF", "thinkingBudget": 0})):
            captured = {}

            def fake_post(url, params, payload, timeout=90.0):
                captured["payload"] = payload
                captured["timeout"] = timeout
                return _ok_resp("Arkadaşlar")

            mgr = APIKeyManager([APIKeySlot("key0", ["gemini-4-helium"])])
            tr = GeminiTranslator(
                mgr,
                RateLimiter(rpm=60, min_delay=0.0),
                post=fake_post,
                thinking_level=configured_level,
            )
            out = asyncio.run(tr.translate_title("Chapter 1: Friends", source_type="wct", chapter_key="1"))
            self.assertEqual(out, "Bölüm 1: Arkadaşlar")
            self.assertEqual(captured["timeout"], 30.0)
            self.assertEqual(captured["payload"]["generationConfig"]["maxOutputTokens"], 512)
            self.assertEqual(captured["payload"]["generationConfig"]["thinkingConfig"], expected)

    def test_get_next_async_max_total_wait_raises_immediately_when_cooldown_exceeds_budget(self):
        mgr = APIKeyManager([APIKeySlot("key0", ["gemini-4-helium"])])
        mgr.mark_model_overloaded("gemini-4-helium", retry_after=60.0, status_code=503)
        with self.assertRaises(ModelCooldownError):
            asyncio.run(mgr.get_next_async(max_total_wait=10.0))

    def test_toc_translate_missing_titles_aborts_quickly_when_all_smart_models_in_long_503(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            toc = TOCManager(cache_dir=root)
            toc.data["wct"] = {"10": {"1": {"orig": "Chapter 1: Friends", "tr": "", "url": "https://example.org/1"}}}
            toc.save()
            cfg = Config(
                api_keys=[APIKeyEntry("key0", ["gemini-4-helium"])],
                glossary=GlossaryConfig(enabled=False),
                rate_limit=RateLimitConfig(rpm=60, delay_between_requests=0),
            )
            calls = []

            def fake_post(url, params, payload, timeout=90.0):
                calls.append(1)
                raise APIHTTPError(503, retry_after=60.0)

            with patch("src.toc_manager._post_json_sync", side_effect=fake_post), \
                    patch("src.config.get_platform_paths", return_value=(root,) * 5):
                with self.assertRaises(TranslationError):
                    asyncio.run(toc.translate_missing_titles("wct", 10, cfg))

            self.assertGreaterEqual(len(calls), 1)
            self.assertLessEqual(len(calls), 8)


if __name__ == "__main__":
    unittest.main()
