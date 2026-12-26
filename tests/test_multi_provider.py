"""Unit tests for multi-provider support (DeepSeek + OpenAI-compatible) and separate thinking levels."""
import asyncio
import json
import tempfile
import unittest

from src.ai_providers import (
    PROVIDERS,
    get_provider_spec,
    normalize_provider_id,
    normalize_thinking_level,
    resolve_chat_completions_url,
)
from src.android_bridge import EMTBridge
from src.api_manager import APIKeyManager, APIKeySlot
from src.config_schema import normalize_settings
from src.exceptions import ConfigValidationError
from src.gemini_client import (
    GeminiClient,
    _gemini_payload_to_openai,
    _openai_response_to_gemini,
)
from src.rate_limiter import RateLimiter
from src.translation_qa import normalize_turkish_punctuation
from src.translator import GeminiTranslator


class MultiProviderTests(unittest.TestCase):
    def test_provider_catalog_and_url_resolution(self):
        self.assertEqual(set(PROVIDERS.keys()), {"gemini", "deepseek", "openrouter"})
        self.assertNotIn("openai", PROVIDERS)
        self.assertNotIn("groq", PROVIDERS)
        self.assertNotIn("cerebras", PROVIDERS)
        self.assertNotIn("custom", PROVIDERS)
        self.assertEqual(normalize_provider_id("DEEPSEEK"), "deepseek")
        self.assertEqual(normalize_provider_id("unknown"), "gemini")
        self.assertEqual(get_provider_spec("deepseek").default_models, ("deepseek-flash",))
        self.assertEqual(get_provider_spec("openrouter").default_models, ())
        self.assertEqual(
            resolve_chat_completions_url("deepseek"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            resolve_chat_completions_url("openrouter"),
            "https://openrouter.ai/api/v1/chat/completions",
        )

    def test_schema_validates_provider_and_separate_thinking_levels(self):
        norm = normalize_settings({
            "ai_provider": "DeepSeek",
            "custom_api_base_url": "https://api.example.com/v1",
            "translation_thinking_level": "off",
            "speaker_thinking_level": "HIGH",
        })
        self.assertEqual(norm["ai_provider"], "deepseek")
        self.assertEqual(norm["translation_thinking_level"], "off")
        self.assertEqual(norm["speaker_thinking_level"], "high")
        self.assertEqual(normalize_thinking_level("disabled"), "off")

        # Removed legacy providers gracefully migrate to gemini instead of crashing
        for legacy in ("openai", "groq", "cerebras", "custom"):
            self.assertEqual(normalize_settings({"ai_provider": legacy})["ai_provider"], "gemini")

        with self.assertRaises(ConfigValidationError):
            normalize_settings({"ai_provider": "invalid_provider"})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"custom_api_base_url": "not-a-url"})
        with self.assertRaises(ConfigValidationError):
            normalize_settings({"speaker_thinking_level": "turbo"})

    def test_deepseek_payload_translation_all_thinking_levels(self):
        base = {
            "systemInstruction": {"parts": [{"text": "SYS"}]},
            "contents": [{"role": "user", "parts": [{"text": "USR"}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 8192},
        }
        # off -> thinking disabled
        p_off = dict(base, generationConfig={**base["generationConfig"], "thinkingConfig": {"thinkingLevel": "OFF", "thinkingBudget": 0}})
        oa_off = _gemini_payload_to_openai(p_off, "deepseek-flash", "deepseek")
        self.assertEqual(oa_off["thinking"], {"type": "disabled"})
        self.assertNotIn("reasoning_effort", oa_off)

        # low -> enabled + low + scaled max_tokens
        p_low = dict(base, generationConfig={**base["generationConfig"], "thinkingConfig": {"thinkingLevel": "LOW"}})
        oa_low = _gemini_payload_to_openai(p_low, "deepseek-flash", "deepseek")
        self.assertEqual(oa_low["thinking"], {"type": "enabled"})
        self.assertEqual(oa_low["reasoning_effort"], "low")
        self.assertGreaterEqual(oa_low["max_tokens"], 16384)

        # high -> enabled + high + scaled max_tokens
        p_high = dict(base, generationConfig={**base["generationConfig"], "thinkingConfig": {"thinkingLevel": "HIGH"}})
        oa_high = _gemini_payload_to_openai(p_high, "deepseek-flash", "deepseek")
        self.assertEqual(oa_high["thinking"], {"type": "enabled"})
        self.assertEqual(oa_high["reasoning_effort"], "high")
        self.assertGreaterEqual(oa_high["max_tokens"], 32768)

    def test_openai_adapter_end_to_end_via_translator(self):
        captured = []

        def fake_post(url, params, payload, timeout=90.0):
            captured.append((url, payload))
            return {
                "choices": [
                    {"message": {"role": "assistant", "content": "[1] «Merhaba» dünya."}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155},
            }

        mgr = APIKeyManager(
            [APIKeySlot(key="sk-test-deepseek-key-1234567890", models=["deepseek-flash"])],
            provider="deepseek",
        )
        limiter = RateLimiter(rpm=60, min_delay=0.0)
        tr = GeminiTranslator(mgr, limiter, post=fake_post, thinking_level="low")
        results = asyncio.run(tr.translate_batch(["こんにちは世界。"]))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].translated, '"Merhaba" dünya.')
        self.assertEqual(results[0].tokens_used, 155)
        self.assertEqual(captured[0][0], "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(captured[0][1]["model"], "deepseek-flash")
        self.assertEqual(captured[0][1]["reasoning_effort"], "low")

    def test_normalize_turkish_punctuation_cleans_guillemets(self):
        self.assertEqual(normalize_turkish_punctuation("《Sevgili Çocuklar》 ve «Şehvet»"), '"Sevgili Çocuklar" ve "Şehvet"')

    def test_bridge_provider_switch_isolates_keys_and_models(self):
        with tempfile.TemporaryDirectory(prefix="emt-multi-") as tmp:
            bridge = EMTBridge(tmp)
            # Default is gemini
            s0 = json.loads(bridge.get_settings_snapshot())
            self.assertEqual(s0["ai_provider"], "gemini")
            self.assertEqual(s0["translation_thinking_level"], "low")
            self.assertEqual(s0["speaker_thinking_level"], "low")
            self.assertEqual([p["id"] for p in s0["provider_options"]], ["gemini", "deepseek", "openrouter"])

            # Add Gemini key
            g_res = json.loads(bridge.add_api_key("AIzaSyGeminiTestKey1234567890"))
            self.assertTrue(g_res["ok"])
            self.assertEqual(len(g_res["api_keys"]), 1)

            # Switch to DeepSeek -> empty keys, ONLY deepseek-flash default model
            ds_sw = json.loads(bridge.set_ai_provider("deepseek"))
            self.assertTrue(ds_sw["ok"])
            self.assertEqual(ds_sw["ai_provider"], "deepseek")
            self.assertEqual(ds_sw["api_keys"], [])
            self.assertEqual(ds_sw["models"], ["deepseek-flash"])

            # Add DeepSeek key + custom model with slash, then reset back to ONLY deepseek-flash
            ds_k = json.loads(bridge.add_api_key("sk-deepseek-test-key-1234567890"))
            self.assertTrue(ds_k["ok"])
            self.assertEqual(len(ds_k["api_keys"]), 1)
            add_m = json.loads(bridge.add_model("deepseek/deepseek-chat"))
            self.assertTrue(add_m["ok"])
            self.assertIn("deepseek/deepseek-chat", add_m["models"])
            ds_rst = json.loads(bridge.reset_models())
            self.assertTrue(ds_rst["ok"])
            self.assertEqual(ds_rst["models"], ["deepseek-flash"])

            # Switch to OpenRouter -> empty keys AND empty default model list
            or_sw = json.loads(bridge.set_ai_provider("openrouter"))
            self.assertTrue(or_sw["ok"])
            self.assertEqual(or_sw["ai_provider"], "openrouter")
            self.assertEqual(or_sw["api_keys"], [])
            self.assertEqual(or_sw["models"], [])

            # With key but no models, start_translation fails with code="no_model"
            or_k = json.loads(bridge.add_api_key("sk-or-v1-test-key-1234567890"))
            self.assertTrue(or_k["ok"])
            no_m = json.loads(bridge.start_translation("syosetu", 10, "1"))
            self.assertFalse(no_m["ok"])
            self.assertEqual(no_m["code"], "no_model")

            # Add user model, delete even the last model, and verify reset stays empty
            or_add = json.loads(bridge.add_model("deepseek/deepseek-chat:free"))
            self.assertTrue(or_add["ok"])
            self.assertEqual(or_add["models"], ["deepseek/deepseek-chat:free"])
            or_del = json.loads(bridge.delete_model("deepseek/deepseek-chat:free"))
            self.assertTrue(or_del["ok"])
            self.assertEqual(or_del["models"], [])
            json.loads(bridge.add_model("qwen/qwen3-235b-a22b"))
            or_rst = json.loads(bridge.reset_models())
            self.assertTrue(or_rst["ok"])
            self.assertEqual(or_rst["models"], [])

            # Switch back to Gemini -> Gemini key is still intact!
            back = json.loads(bridge.set_ai_provider("gemini"))
            self.assertTrue(back["ok"])
            self.assertEqual(back["ai_provider"], "gemini")
            self.assertEqual(len(back["api_keys"]), 1)
            self.assertIn("gemini-4-helium", back["models"])


if __name__ == "__main__":
    unittest.main()
