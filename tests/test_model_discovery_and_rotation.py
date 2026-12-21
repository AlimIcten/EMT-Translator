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
        self.assertEqual(q_list[0], "gemini-4-helium")
        self.assertEqual(q_list[1], "gemini-4-hydrogen")
        self.assertTrue(q_list[-1].endswith("lite"))

        quota_list = sort_models_for_mode(raw, "quota")
        self.assertEqual(quota_list[:2], ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(quota_list[-1], "gemini-4-hydrogen")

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
        self.assertEqual(selected_names, ["gemini-4-helium", "gemini-4-hydrogen", "gemini-3.8-flash"])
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

    def test_per_model_rpm_defaults_and_effective_caps(self):
        from src.model_discovery import default_model_rpm, effective_model_rpm
        self.assertEqual(default_model_rpm("gemini-4-helium"), 5)
        self.assertEqual(default_model_rpm("gemini-4-hydrogen"), 5)
        self.assertEqual(default_model_rpm("gemini-3.8-flash"), 5)
        self.assertEqual(default_model_rpm("gemini-3.7-flash"), 5)
        self.assertEqual(default_model_rpm("gemini-3.5-flash-lite"), 15)
        self.assertEqual(default_model_rpm("gemini-3.1-flash-lite"), 15)
        self.assertIsNone(default_model_rpm("first"))
        self.assertEqual(effective_model_rpm("gemini-4-helium", 14), 5)
        self.assertEqual(effective_model_rpm("gemini-3.5-flash-lite", 14), 15)
        self.assertEqual(effective_model_rpm("custom-model", 9), 9)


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

    def test_per_pair_5_rpm_rotates_to_second_key_and_exhausted_helium_falls_to_hydrogen(self):
        import asyncio
        from src.api_budget import APIBudget
        from src.exceptions import APIHTTPError

        now = {"t": 1793059200.0}
        with tempfile.TemporaryDirectory() as tmp:
            budget = APIBudget(Path(tmp), rpm=120, min_delay=0.0, clock=lambda: now["t"])
            slots = [
                APIKeySlot("keyA", ["gemini-4-helium", "gemini-4-hydrogen"]),
                APIKeySlot("keyB", ["gemini-4-helium", "gemini-4-hydrogen"]),
            ]
            mgr = APIKeyManager(slots, budget=budget, rotate_keys=True)

            # Consume 5 requests on keyA/helium directly via budget
            for _ in range(5):
                attempt, wait, unavail = budget.reserve("keyA", "gemini-4-helium", pair_rpm=5)
                self.assertIsNotNone(attempt, f"expected permit, wait={wait}, unavail={unavail}")
            # 6th request on keyA/helium is blocked by per-pair 5 RPM window
            attempt, wait, unavail = budget.reserve("keyA", "gemini-4-helium", pair_rpm=5)
            self.assertIsNone(attempt)
            self.assertFalse(unavail)
            self.assertGreater(wait, 50.0)

            # Manager immediately picks keyB on gemini-4-helium without waiting!
            picked = mgr.get_next()
            self.assertEqual((picked.model_name, picked.key), ("gemini-4-helium", "keyB"))
            # Consume keyB's 5 RPM window as well
            for _ in range(5):
                self.assertIsNotNone(asyncio.run(mgr.acquire_usage(picked)))
            # When both keys hit their 5-RPM window, stay on gemini-4-helium (do NOT drop to hydrogen yet)
            still_helium = mgr.get_next()
            self.assertEqual(still_helium.model_name, "gemini-4-helium")

            # Daily quota 429 cools down keyA/helium for 30 min -> switches to keyB/helium
            mgr.apply_http_error(APIKeyManager([slots[0]], budget=budget).model_configs[0],
                                 APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            waits_after_daily = budget.availability([
                ("keyA", "gemini-4-helium", 2000, 2000),
                ("keyB", "gemini-4-helium", 2000, 2000),
            ])
            self.assertFalse(waits_after_daily[0][0])
            self.assertGreaterEqual(waits_after_daily[0][1], APIKeyManager.DAILY_QUOTA_COOLDOWN - 1)
            self.assertEqual(mgr.get_next().key, "keyB")

            # Exhaust keyB/helium daily quota as well -> falls cleanly to gemini-4-hydrogen on keyA
            mgr.apply_http_error(mgr.get_next(), APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            fallback = mgr.get_next()
            self.assertEqual(fallback.model_name, "gemini-4-hydrogen")
            self.assertEqual(fallback.key, "keyA")

    def test_daily_quota_429_parsed_from_json_and_fast_switch_flag(self):
        from unittest.mock import patch
        from src.gemini_client import post_json_sync
        from src.exceptions import APIHTTPError

        err_body = json.dumps({
            "error": {
                "code": 429,
                "message": "Quota exceeded for quota metric 'Generate Content API requests per day'",
                "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}]}],
            }
        }).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(429, {}, err_body)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_json_sync("https://example.invalid/x", {"key": "k"}, {})
        self.assertTrue(ctx.exception.daily_quota_exhausted)
        self.assertNotIn("Quota exceeded", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
