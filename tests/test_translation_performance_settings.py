"""Unit tests for translation thinking level, chunk size, batch chars, and speaker window settings."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from src.android_bridge import EMTBridge
from src.api_manager import APIKeyManager, APIKeySlot
from src.config_schema import normalize_settings
from src.exceptions import APIHTTPError, ConfigValidationError
from src.rate_limiter import RateLimiter
from src.translator import GeminiTranslator


class TranslationPerformanceSettingsTests(unittest.TestCase):
    def test_schema_accepts_valid_and_rejects_invalid_values(self):
        norm = normalize_settings({
            "translation_thinking_level": "MINIMAL",
            "translation_batch_chars": 7500,
            "translation_chunk_size": 24,
            "speaker_window_size": 100,
        })
        self.assertEqual(norm["translation_thinking_level"], "minimal")
        self.assertEqual(norm["translation_batch_chars"], 7500)
        self.assertEqual(norm["translation_chunk_size"], 24)
        self.assertEqual(norm["speaker_window_size"], 100)

        with self.assertRaises(ConfigValidationError):
            normalize_settings({"translation_thinking_level": "extreme"})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"translation_batch_chars": 500})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"translation_batch_chars": 14500})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"translation_chunk_size": 50})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"speaker_window_size": 10})
        # Boundary values accepted
        hi = normalize_settings({"translation_batch_chars": 14000, "translation_chunk_size": 45})
        self.assertEqual(hi["translation_batch_chars"], 14000)
        self.assertEqual(hi["translation_chunk_size"], 45)

    def test_translator_applies_thinking_config_and_falls_back_on_http_400(self):
        seen_payloads = []

        def fake_post(url, params, payload, timeout=90.0):
            seen_payloads.append(payload)
            if "thinkingConfig" in payload.get("generationConfig", {}):
                raise APIHTTPError(400, reason="thinkingConfig unsupported")
            return {
                "candidates": [{"content": {"parts": [{"text": "[1] Merhaba."}]}}],
                "usageMetadata": {"totalTokenCount": 42},
            }

        mgr = APIKeyManager([APIKeySlot(key="AIzaSyTestKey1234567890", models=["gemini-legacy"])])
        limiter = RateLimiter(rpm=60, min_delay=0.0)
        tr = GeminiTranslator(
            mgr, limiter, post=fake_post,
            thinking_level="low", default_chunk_size=18, default_batch_chars=5000,
        )
        results = asyncio.run(tr.translate_batch(["こんにちは。"]))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].translated, "Merhaba.")
        self.assertEqual(len(seen_payloads), 2)
        self.assertEqual(
            seen_payloads[0]["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "LOW"},
        )
        self.assertEqual(seen_payloads[0]["generationConfig"]["maxOutputTokens"], 16384)
        self.assertNotIn("thinkingConfig", seen_payloads[1]["generationConfig"])
        self.assertNotIn("systemInstruction", seen_payloads[1])

    def test_translator_default_thinking_mode_omits_thinking_config(self):
        seen_payloads = []

        def fake_post(url, params, payload, timeout=90.0):
            seen_payloads.append(payload)
            return {
                "candidates": [{"content": {"parts": [{"text": "[1] Selam."}]}}],
                "usageMetadata": {"totalTokenCount": 30},
            }

        mgr = APIKeyManager([APIKeySlot(key="AIzaSyTestKey1234567890", models=["gemini-4-helium"])])
        limiter = RateLimiter(rpm=60, min_delay=0.0)
        tr = GeminiTranslator(
            mgr, limiter, post=fake_post,
            thinking_level="default", default_chunk_size=10, default_batch_chars=2500,
        )
        asyncio.run(tr.translate_batch(["やあ。"]))
        self.assertEqual(len(seen_payloads), 1)
        self.assertNotIn("thinkingConfig", seen_payloads[0]["generationConfig"])
        self.assertEqual(seen_payloads[0]["generationConfig"]["maxOutputTokens"], 8192)

    def test_bridge_persists_and_returns_performance_settings(self):
        with tempfile.TemporaryDirectory(prefix="emt-perf-") as tmp:
            bridge = EMTBridge(tmp)
            snap0 = json.loads(bridge.get_settings_snapshot())
            self.assertTrue(snap0["ok"])
            self.assertEqual(snap0["translation_thinking_level"], "low")
            self.assertEqual(snap0["translation_batch_chars"], 8500)
            self.assertEqual(snap0["translation_chunk_size"], 28)
            self.assertEqual(snap0["speaker_window_size"], 80)

            self.assertTrue(json.loads(bridge.save_setting("translation_thinking_level", '"minimal"'))["ok"])
            self.assertTrue(json.loads(bridge.save_setting("translation_batch_chars", "8000"))["ok"])
            self.assertTrue(json.loads(bridge.save_setting("translation_chunk_size", "28"))["ok"])
            self.assertTrue(json.loads(bridge.save_setting("speaker_window_size", "110"))["ok"])

            snap1 = json.loads(bridge.get_settings_snapshot())
            self.assertEqual(snap1["translation_thinking_level"], "minimal")
            self.assertEqual(snap1["translation_batch_chars"], 8000)
            self.assertEqual(snap1["translation_chunk_size"], 28)
            self.assertEqual(snap1["speaker_window_size"], 110)


if __name__ == "__main__":
    unittest.main()
