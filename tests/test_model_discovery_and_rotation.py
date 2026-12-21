"""Offline unit tests for Gemini model discovery, mode sorting, caching, and multi-key rotation."""

import json
from pathlib import Path
import tempfile
import unittest

from src.api_manager import APIKeyManager, APIKeySlot
from src.model_discovery import (
    ModelDiscoveryManager,
    classify_model_tier,
    discover_active_free_tier_models,
    is_translation_candidate_model,
    select_smart_models,
    sort_models_for_mode,
)


class ModelDiscoveryTests(unittest.TestCase):
    def test_candidate_filter_and_tier_classification(self):
        self.assertTrue(is_translation_candidate_model("gemini-4-hydrogen"))
        self.assertTrue(is_translation_candidate_model("gemini-3.5-flash-lite"))
        self.assertFalse(is_translation_candidate_model("gemini-2.5-tts"))
        self.assertFalse(is_translation_candidate_model("gemini-image-preview"))
        self.assertFalse(is_translation_candidate_model("gemini-embedding-001"))
        self.assertFalse(is_translation_candidate_model("gemini-helium"))

        self.assertEqual(classify_model_tier("gemini-4-hydrogen"), "smart")
        self.assertEqual(classify_model_tier("gemini-2.5-pro"), "smart")
        self.assertEqual(classify_model_tier("gemini-3.8-flash"), "balanced")
        self.assertEqual(classify_model_tier("gemini-3.5-flash-lite"), "lite")

    def test_sort_models_for_quality_quota_and_custom_modes(self):
        raw = [
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-4-hydrogen",
            "gemini-3.1-flash-lite",
            "gemini-4-helium",
        ]
        q_list = sort_models_for_mode(raw, "quality")
        self.assertEqual(q_list[0], "gemini-4-hydrogen")
        self.assertEqual(q_list[1], "gemini-4-helium")
        self.assertTrue(q_list[-1].endswith("lite"))

        quota_list = sort_models_for_mode(raw, "quota")
        self.assertEqual(quota_list[:2], ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(quota_list[-1], "gemini-4-helium")

        self.assertEqual(sort_models_for_mode(raw, "custom"), raw)

    def test_select_smart_models_never_returns_lite(self):
        smarts = select_smart_models(["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertTrue(smarts)
        self.assertTrue(all("lite" not in m.lower() for m in smarts))

        empty = select_smart_models(["gemini-3.5-flash-lite"], cached_models=[], defaults=["gemini-3.1-flash-lite"])
        self.assertEqual(empty, [])

    def test_discover_probes_and_falls_back_to_second_key(self):
        calls = []

        def fake_http(method, url, headers, body=None, timeout=15.0):
            key = headers.get("x-goog-api-key")
            calls.append((method, key, url))
            if method == "GET":
                if key == "bad-key":
                    return 403, {}, b"{}"
                return 200, {}, json.dumps({
                    "models": [
                        {"name": "models/gemini-4-hydrogen", "displayName": "H", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-4-helium", "displayName": "He", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-3.8-flash", "displayName": "F", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.0-dead", "displayName": "D", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.5-paid-only", "displayName": "P", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-tts-1", "displayName": "TTS", "supportedGenerationMethods": ["generateContent"]},
                    ]
                }).encode("utf-8")
            if "gemini-4-hydrogen" in url:
                return 200, {}, b"{}"
            if "gemini-4-helium" in url:
                raise TimeoutError("thinking")
            if "gemini-3.8-flash" in url:
                return 503, {}, b"{}"
            if "gemini-2.0-dead" in url:
                return 404, {}, b"{}"
            return 429, {}, b"{}"

        res = discover_active_free_tier_models(["bad-key", "good-key"], top_n=8, http_request=fake_http)
        selected_names = [item["model_name"] for item in res["selected"]]
        self.assertEqual(selected_names, ["gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash"])
        self.assertEqual(res["probed_count"], 5)

    def test_discovery_manager_cache_ttl_and_custom_merge(self):
        now = {"t": 1000.0}
        reqs = {"n": 0}

        def fake_http(method, url, headers, body=None, timeout=15.0):
            reqs["n"] += 1
            if method == "GET":
                return 200, {}, json.dumps({
                    "models": [
                        {"name": "models/gemini-4-hydrogen", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.0-old-dead", "supportedGenerationMethods": ["generateContent"]},
                    ]
                }).encode("utf-8")
            if "gemini-2.0-old-dead" in url:
                return 404, {}, b"{}"
            return 200, {}, b"{}"

        with tempfile.TemporaryDirectory() as tmp:
            mgr = ModelDiscoveryManager(Path(tmp), http_request=fake_http, clock=lambda: now["t"])
            res1 = mgr.discover_and_merge(["k1"], ["gemini-3.5-flash", "gemini-2.0-old-dead"], mode="custom", force=True)
            self.assertTrue(res1["updated"])
            self.assertEqual(res1["models"], ["gemini-3.5-flash", "gemini-4-hydrogen"])
            first_reqs = reqs["n"]

            # Within 7 days, non-forced refresh skips network
            res2 = mgr.discover_and_merge(["k1"], res1["models"], mode="quality", force=False)
            self.assertFalse(res2["updated"])
            self.assertEqual(reqs["n"], first_reqs)


class MultiKeyRotationTests(unittest.TestCase):
    def test_round_robin_rotates_keys_on_same_smart_model_only_after_confirm(self):
        slots = [
            APIKeySlot("keyA", ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]),
            APIKeySlot("keyB", ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]),
            APIKeySlot("keyC", ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]),
        ]
        mgr = APIKeyManager(slots, rotate_keys=True)

        # Repeated read-only get_next() calls are deterministic before confirm_usage()
        self.assertEqual(mgr.get_next().key, "keyA")
        self.assertEqual(mgr.get_next().key, "keyA")

        seen = []
        for _ in range(6):
            pair = mgr.get_next()
            self.assertEqual(pair.model_name, "gemini-4-hydrogen")
            seen.append(pair.key)
            mgr.confirm_usage(pair)
        self.assertEqual(seen, ["keyA", "keyB", "keyC", "keyA", "keyB", "keyC"])

    def test_rate_limited_key_skips_to_next_key_same_smart_model(self):
        slots = [
            APIKeySlot("keyA", ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]),
            APIKeySlot("keyB", ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]),
        ]
        mgr = APIKeyManager(slots, rotate_keys=True)
        first = mgr.get_next()
        self.assertEqual(first.key, "keyA")
        mgr.mark_rate_limited(first, cooldown=60)
        nxt = mgr.get_next()
        self.assertEqual(nxt.model_name, "gemini-4-hydrogen")
        self.assertEqual(nxt.key, "keyB")


if __name__ == "__main__":
    unittest.main()
