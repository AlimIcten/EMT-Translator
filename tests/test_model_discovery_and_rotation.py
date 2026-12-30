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
        self.assertTrue(is_translation_candidate_model("gemini-helium"))
        self.assertTrue(is_translation_candidate_model("gemini-3.5-flash-lite"))
        self.assertTrue(is_translation_candidate_model("gemini-3-flash-preview"))
        self.assertFalse(is_translation_candidate_model("gemini-2.5-flash-lite"))
        self.assertFalse(is_translation_candidate_model("gemini-2.0-flash-lite"))
        self.assertFalse(is_translation_candidate_model("gemini-2.5-tts"))
        self.assertFalse(is_translation_candidate_model("gemini-image-preview"))
        self.assertFalse(is_translation_candidate_model("gemini-embedding-001"))

        self.assertEqual(classify_model_tier("gemini-helium"), "smart")
        self.assertEqual(classify_model_tier("gemini-4-hydrogen"), "smart")
        self.assertEqual(classify_model_tier("gemini-2.5-pro"), "smart")
        self.assertEqual(classify_model_tier("gemini-3.8-flash"), "balanced")
        self.assertEqual(classify_model_tier("gemini-3.5-flash-lite"), "lite")

    def test_sort_models_for_quality_quota_and_custom_modes(self):
        raw = [
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-3-flash-preview",
            "gemini-4-hydrogen",
            "gemini-3.1-flash-lite",
            "gemini-helium",
        ]
        q_list = sort_models_for_mode(raw, "quality")
        self.assertEqual(q_list[0], "gemini-helium")
        self.assertEqual(q_list[1], "gemini-4-hydrogen")
        self.assertEqual(q_list[2], "gemini-3.8-flash")
        self.assertEqual(q_list[3], "gemini-3-flash-preview")
        self.assertEqual(q_list[4:], ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])

        quota_list = sort_models_for_mode(raw, "quota")
        self.assertEqual(quota_list[:2], ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(quota_list[-1], "gemini-4-hydrogen")

        self.assertEqual(sort_models_for_mode(raw, "custom"), raw)

    def test_default_models_match_verified_free_tier_without_legacy_25_lite(self):
        from src.config import ConfigManager, DEFAULT_GEMINI_MODELS, USER_MODELS_FILENAME
        self.assertEqual(DEFAULT_GEMINI_MODELS[0], "gemini-helium")
        self.assertIn("gemini-3-flash-preview", DEFAULT_GEMINI_MODELS)
        self.assertNotIn("gemini-4-helium", DEFAULT_GEMINI_MODELS)
        self.assertNotIn("gemini-3.7-flash", DEFAULT_GEMINI_MODELS)
        self.assertNotIn("gemini-3.5-flash", DEFAULT_GEMINI_MODELS)
        self.assertNotIn("gemini-2.5-flash-lite", DEFAULT_GEMINI_MODELS)

        # Saved legacy gemini-4-helium automatically normalizes to gemini-helium on load
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / USER_MODELS_FILENAME).write_text(
                json.dumps(["gemini-4-helium", "gemini-4-hydrogen", "gemini-helium"]),
                encoding="utf-8",
            )
            cm = ConfigManager(
                paths=(root, root, root, root, root),
                environment={},
                settings_loader=lambda: {},
                platform_name="linux",
            )
            cfg = cm.load()
            self.assertEqual(cfg.models, ["gemini-helium", "gemini-4-hydrogen"])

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
            # When both keys hit their 5-RPM window with long wait (~60s > 12s) and a
            # comparable smart model (gemini-4-hydrogen) is immediately ready, switch to avoid stalling.
            switched = mgr.get_next()
            self.assertEqual(switched.model_name, "gemini-4-hydrogen")
            # Advance 50s so remaining wait on helium is 10s (<= 12s): stays on helium to protect top quality!
            now["t"] += 50.0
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

    def test_single_key_gemini_bypasses_global_rpm_and_cross_model_delay(self):
        import asyncio
        from src.api_budget import APIBudget

        now = {"t": 1793059200.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Tight legacy global policy (12 RPM, 2.0s delay) must NOT throttle single-key Gemini!
            budget = APIBudget(Path(tmp), rpm=12, min_delay=2.0, clock=lambda: now["t"])
            mgr = APIKeyManager(
                [APIKeySlot("singleKey", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])],
                budget=budget,
            )
            lite35 = mgr.get_next()
            self.assertEqual(lite35.model_name, "gemini-3.5-flash-lite")
            # 15 requests spaced by 0.6s (total 8.4s < 60s) must all succeed without hitting global 12 RPM!
            for i in range(15):
                att = asyncio.run(mgr.acquire_usage(lite35))
                self.assertIsNotNone(att, f"request {i + 1}/15 unexpectedly blocked")
                now["t"] += 0.6
            # 16th request on 3.5-flash-lite has > 50s RPM wait -> switches immediately (0s!) to 3.1-flash-lite
            nxt = mgr.get_next()
            self.assertEqual(nxt.model_name, "gemini-3.1-flash-lite")
            att2 = asyncio.run(mgr.acquire_usage(nxt))
            self.assertIsNotNone(att2)

    def test_long_rpm_wait_never_downgrades_smart_model_to_lite(self):
        import asyncio
        from src.api_budget import APIBudget

        now = {"t": 1793059200.0}
        with tempfile.TemporaryDirectory() as tmp:
            budget = APIBudget(Path(tmp), rpm=12, min_delay=0.0, clock=lambda: now["t"])
            mgr = APIKeyManager(
                [APIKeySlot("k1", ["gemini-helium", "gemini-3.5-flash-lite"])],
                budget=budget,
            )
            helium = mgr.get_next()
            for _ in range(5):
                self.assertIsNotNone(asyncio.run(mgr.acquire_usage(helium)))
            # Even though wait is 60s > 12s, only lite is below helium -> must stay on helium!
            self.assertEqual(mgr.get_next().model_name, "gemini-helium")

    def test_5xx_and_transport_failures_refund_rpm_window_but_429_does_not(self):
        import asyncio
        from src.api_budget import APIBudget
        from src.exceptions import APIHTTPError, APITransportError, RateLimitError
        from src.gemini_client import GeminiClient
        from src.rate_limiter import RateLimiter

        now = {"t": 1793059200.0}
        with tempfile.TemporaryDirectory() as tmp:
            budget = APIBudget(Path(tmp), rpm=12, min_delay=0.0, clock=lambda: now["t"])
            mgr = APIKeyManager([APIKeySlot("k1", ["gemini-helium"])], budget=budget)
            limiter = RateLimiter(rpm=12, min_delay=0.0)

            # 3 rapid 503s + 2 transport errors via budget directly must refund RPM window slots
            for _ in range(3):
                att, wait, _ = budget.reserve("k1", "gemini-helium", pair_rpm=5, per_key_pacing=True, key_delay=0.0)
                self.assertIsNotNone(att)
                budget.finish(att, failed=True, refund_rpm=True)
                # Idempotent second finish must not pop another timestamp
                budget.finish(att, failed=True, refund_rpm=True)

            # Still all 5 RPM slots available!
            for i in range(5):
                att, wait, _ = budget.reserve("k1", "gemini-helium", pair_rpm=5, per_key_pacing=True, key_delay=0.0)
                self.assertIsNotNone(att, f"healthy slot {i + 1}/5 was consumed by refunded 503s")
                budget.finish(att, 10)

            # Now test via GeminiClient: 503 refunds, transport error refunds, 429 does NOT refund
            now["t"] += 61.0
            mode = {"exc": APIHTTPError(503, reason="OVERLOADED")}

            def fake_post(url, params, payload, timeout=90.0):
                if mode["exc"] is not None:
                    raise mode["exc"]
                return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {"totalTokenCount": 5}}

            client = GeminiClient(mgr, limiter, post=fake_post)
            pair = mgr.get_next()
            with self.assertRaises(APIHTTPError):
                asyncio.run(client.generate(pair, {}))
            self.assertEqual(budget.pair_rpm_waits([("k1", "gemini-helium", 1)]), [0.0])

            # Clear 503 cooldown and verify transport error also refunds
            budget.reenable([("k1", "gemini-helium")], clear_cooldowns=True)
            mgr._refresh_cooldowns()
            mode["exc"] = APITransportError(timed_out=True)
            with self.assertRaises(APITransportError):
                asyncio.run(client.generate(pair, {}))
            self.assertEqual(budget.pair_rpm_waits([("k1", "gemini-helium", 1)]), [0.0])

            # 429 MUST keep the slot consumed (never refund rate limits)
            mode["exc"] = APIHTTPError(429, reason="RATE_LIMITED")
            with self.assertRaises(RateLimitError):
                asyncio.run(client.generate(pair, {}))
            self.assertGreater(budget.pair_rpm_waits([("k1", "gemini-helium", 1)])[0], 50.0)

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
