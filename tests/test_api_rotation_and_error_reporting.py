"""Comprehensive offline tests for API rotation, error classification, PT midnight reset,
per-key pacing, preflight checks, structured job outcomes, and bridge key testing.
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, patch

from src.android_bridge import EMTBridge
from src.api_budget import APIBudget, seconds_until_next_pacific_midnight
from src.api_manager import APIKeyManager, APIKeySlot, preflight_api_pool
from src.config import APIKeyEntry, Config, OutputConfig
from src.exceptions import (
    APIHTTPError,
    APIPairUnavailableError,
    APITransportError,
    AllKeysExhaustedError,
    ModelCooldownError,
    TranslationError,
)
from src.gemini_client import GeminiClient, post_openai_json_sync
from src.glossary import Glossary
from src.pipeline import TranslationJobOutcome, TranslationPipeline, _classify_translation_exception
from src.rate_limiter import RateLimiter
from src.translation_controller import TranslationController
from src.translator import GeminiTranslator, MAX_CONSECUTIVE_TRANSPORT_ERRORS, TranslationResult


class PacificMidnightTests(unittest.TestCase):
    def test_winter_pst_and_summer_pdt_boundaries(self):
        # 2026-01-15 00:00 UTC = 2026-01-14 16:00 PST -> 8h (28800s) + 120s buffer
        ts_winter = datetime(2026, 1, 15, 0, 0, tzinfo=timezone.utc).timestamp()
        self.assertAlmostEqual(seconds_until_next_pacific_midnight(ts_winter), 28800.0 + 120.0, delta=1.0)

        # 2026-07-15 00:00 UTC = 2026-07-14 17:00 PDT -> 7h (25200s) + 120s buffer
        ts_summer = datetime(2026, 7, 15, 0, 0, tzinfo=timezone.utc).timestamp()
        self.assertAlmostEqual(seconds_until_next_pacific_midnight(ts_summer), 25200.0 + 120.0, delta=1.0)

    def test_dst_transitions_year_rollover_and_min_clamp(self):
        # 2026 DST starts Sun Mar 8 (10:00 UTC), ends Sun Nov 1 (09:00 UTC)
        # Mar 8 08:05 UTC = Mar 8 00:05 PST -> next midnight is Mar 9 00:00 PDT = Mar 9 07:00 UTC (22h55m)
        ts_spring = datetime(2026, 3, 8, 8, 5, tzinfo=timezone.utc).timestamp()
        self.assertAlmostEqual(seconds_until_next_pacific_midnight(ts_spring), (22 * 3600 + 55 * 60) + 120.0, delta=1.0)

        # Nov 1 08:00 UTC = Nov 1 01:00 PDT -> next midnight is Nov 2 00:00 PST = Nov 2 08:00 UTC (24h)
        ts_fall = datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc).timestamp()
        self.assertAlmostEqual(seconds_until_next_pacific_midnight(ts_fall), 24 * 3600 + 120.0, delta=1.0)

        # Dec 31 23:00 UTC = Dec 31 15:00 PST -> next midnight is Jan 1 00:00 PST = Jan 1 08:00 UTC (9h)
        ts_newyear = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc).timestamp()
        self.assertAlmostEqual(seconds_until_next_pacific_midnight(ts_newyear), 9 * 3600 + 120.0, delta=1.0)

        # 10s before PST midnight -> clamped to min_seconds=300
        ts_just_before = datetime(2026, 1, 15, 7, 59, 50, tzinfo=timezone.utc).timestamp()
        self.assertEqual(seconds_until_next_pacific_midnight(ts_just_before), 300.0)


class HTTPClassificationAndBudgetTests(unittest.TestCase):
    def test_openai_402_is_billing_insufficient_not_daily_quota(self):
        err_402 = json.dumps({"error": {"message": "Insufficient Balance"}}).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(402, {}, err_402)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_openai_json_sync("https://example.invalid/v1/chat/completions", "sk-test", {})
        self.assertTrue(ctx.exception.billing_insufficient)
        self.assertFalse(ctx.exception.daily_quota_exhausted)
        self.assertEqual(ctx.exception.error_category, "billing_empty")
        self.assertEqual(ctx.exception.code, "BILLING_INSUFFICIENT")

    def test_openai_403_billing_vs_auth_and_429_billing_vs_daily(self):
        err_403_auth = json.dumps({"error": {"message": "Invalid token"}}).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(403, {}, err_403_auth)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_openai_json_sync("https://example.invalid/v1/chat/completions", "sk-test", {})
        self.assertTrue(ctx.exception.invalid_key)
        self.assertEqual(ctx.exception.error_category, "auth_invalid")

        err_403_bill = json.dumps({"error": {"message": "Account billing disabled"}}).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(403, {}, err_403_bill)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_openai_json_sync("https://example.invalid/v1/chat/completions", "sk-test", {})
        self.assertTrue(ctx.exception.billing_insufficient)
        self.assertEqual(ctx.exception.error_category, "billing_empty")

        err_429_daily = json.dumps({"error": {"message": "Requests per day exceeded"}}).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(429, {}, err_429_daily)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_openai_json_sync("https://example.invalid/v1/chat/completions", "sk-test", {})
        self.assertTrue(ctx.exception.daily_quota_exhausted)
        self.assertEqual(ctx.exception.error_category, "daily_quota")

        err_429_bill = json.dumps({"error": {"message": "Insufficient credit balance"}}).encode("utf-8")
        with patch("src.http_pool.pooled_request_bytes", return_value=(429, {}, err_429_bill)):
            with self.assertRaises(APIHTTPError) as ctx:
                post_openai_json_sync("https://example.invalid/v1/chat/completions", "sk-test", {})
        self.assertTrue(ctx.exception.billing_insufficient)
        self.assertFalse(ctx.exception.daily_quota_exhausted)

    def test_backward_compat_budget_without_optional_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = 1793059200.0
            key_id, pair_id = APIBudget.identifiers("k1", "m1")
            legacy = {
                "version": 1,
                "policy": {"rpm": 12, "delay": 2.0},
                "window": [],
                "last": None,
                "keys": {
                    key_id: {
                        "day": "2026-10-27",
                        "daily": 3,
                        "requests": 10,
                        "tokens": 500,
                        "unknown": 0,
                        "failed": 1,
                        "disabled": False,
                        "until": 0.0,
                    }
                },
                "pairs": {
                    pair_id: {
                        "day": "2026-10-27",
                        "daily": 3,
                        "requests": 10,
                        "tokens": 500,
                        "unknown": 0,
                        "failed": 1,
                        "disabled": False,
                        "until": 0.0,
                    }
                },
                "pending": {},
            }
            (root / ".api-budget.json").write_text(json.dumps(legacy), encoding="utf-8")
            budget = APIBudget(root, clock=lambda: now)
            summary = budget.key_usage_summary("k1", ["m1"])
            self.assertEqual(summary["daily_requests"], 3)
            self.assertEqual(summary["total_requests"], 10)
            self.assertEqual(summary["status_code"], "active")
            self.assertEqual(summary["status_label"], "Aktif")
            self.assertEqual(summary["block_reason"], "")

    def test_reenable_clear_cooldowns_preserves_usage_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = {"t": 1793059200.0}
            budget = APIBudget(Path(tmp), 120, 0.0, clock=lambda: now["t"])
            attempt, _, _ = budget.reserve("k1", "m1")
            budget.finish(attempt, 42, failed=True)
            budget.block("k1", "m1", seconds=3600, reason="daily_quota")
            budget.block("k1", "m1", disabled=True, whole_key=True, reason="auth_invalid")

            # Default clear_cooldowns=False keeps cooldowns intact
            reopened_default = budget.reenable([("k1", "m1")], clear_cooldowns=False)
            self.assertEqual(reopened_default, 1)
            avail = budget.availability([("k1", "m1", 2000, 2000)])[0]
            self.assertEqual(avail, (False, 3600.0))

            # clear_cooldowns=True clears cooldown + reason while preserving counters
            reopened_full = budget.reenable([("k1", "m1")], clear_cooldowns=True)
            self.assertGreaterEqual(reopened_full, 1)
            self.assertEqual(budget.availability([("k1", "m1", 2000, 2000)])[0], (True, 0.0))
            stats = budget.stats(["k1"])
            self.assertEqual(stats, {"requests": 1, "tokens": 42, "unknown": 0, "failed": 1})


class RotationAndHealthAwareTests(unittest.TestCase):
    def test_per_key_pacing_bypasses_global_rpm_and_delay_for_sibling_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = {"t": 1793059200.0}
            # Intentionally tight global policy: 1 RPM / 2.0s delay
            budget = APIBudget(Path(tmp), rpm=1, min_delay=2.0, clock=lambda: now["t"])
            slots = [
                APIKeySlot("kA", ["gemini-4-helium"]),
                APIKeySlot("kB", ["gemini-4-helium"]),
                APIKeySlot("kC", ["gemini-4-helium"]),
            ]
            mgr = APIKeyManager(slots, budget=budget, rotate_keys=True)

            picked = []
            for _ in range(3):
                pair = mgr.get_next()
                attempt = asyncio.run(mgr.acquire_usage(pair))
                self.assertIsNotNone(attempt)
                picked.append(pair.key)
            self.assertEqual(picked, ["kA", "kB", "kC"])

            # Still at same timestamp t: kA is in its 1.5s key_delay -> raises APIPairUnavailableError if forced
            with self.assertRaises(APIPairUnavailableError):
                # Advance past none; sibling kB/kC are also within key_delay now -> actually test with 4th key
                slots2 = [
                    APIKeySlot("kA", ["gemini-4-helium"]),
                    APIKeySlot("kB", ["gemini-4-helium"]),
                ]
                budget2 = APIBudget(Path(tmp) / "sub", rpm=1, min_delay=2.0, clock=lambda: now["t"])
                mgr2 = APIKeyManager(slots2, budget=budget2, rotate_keys=True)
                p_a = mgr2.get_next()
                asyncio.run(mgr2.acquire_usage(p_a))
                # Forcing p_a immediately while p_b is ready triggers fast switch (APIPairUnavailableError)
                asyncio.run(mgr2.acquire_usage(p_a))

    def test_least_used_balancing_survives_manager_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = 1793059200.0
            budget = APIBudget(Path(tmp), rpm=120, min_delay=0.0, clock=lambda: now)
            for _ in range(10):
                att, _, _ = budget.reserve("kA", "gemini-4-helium")
                budget.finish(att, 10)
            # Fresh manager instance with kA having 10 daily requests, kB having 0
            mgr = APIKeyManager(
                [APIKeySlot("kA", ["gemini-4-helium"]), APIKeySlot("kB", ["gemini-4-helium"])],
                budget=budget,
                rotate_keys=True,
            )
            self.assertEqual(mgr.get_next().key, "kB")

    def test_http_401_402_404_400_and_shared_quota_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = {"t": datetime(2026, 1, 15, 0, 0, tzinfo=timezone.utc).timestamp()}
            budget = APIBudget(Path(tmp), rpm=120, min_delay=0.0, clock=lambda: now["t"])
            slots = [
                APIKeySlot("k401", ["m1", "m2"]),
                APIKeySlot("k402", ["m1", "m2"]),
                APIKeySlot("k404", ["m1", "m2"]),
                APIKeySlot("k400", ["m1", "m2"]),
            ]
            mgr = APIKeyManager(slots, budget=budget, rotate_keys=True)
            by_key = {(c.key, c.model_name): c for c in mgr.model_configs}

            # 401 disables whole key with auth_invalid
            mgr.apply_http_error(by_key[("k401", "m1")], APIHTTPError(401, reason="API_KEY_INVALID"))
            s401 = budget.key_usage_summary("k401", ["m1", "m2"])
            self.assertTrue(s401["is_disabled"])
            self.assertEqual(s401["status_code"], "auth_invalid")

            # 402 soft-cools whole key (NOT disabled=True) with billing_empty
            mgr.apply_http_error(by_key[("k402", "m1")], APIHTTPError(402, reason="BILLING_INSUFFICIENT"))
            s402 = budget.key_usage_summary("k402", ["m1", "m2"])
            self.assertFalse(s402["is_disabled"])
            self.assertEqual(s402["status_code"], "billing_empty")
            self.assertGreater(s402["cooldown_seconds"], 1000)

            # 404 disables only that pair with model_not_found
            mgr.apply_http_error(by_key[("k404", "m1")], APIHTTPError(404))
            s404 = budget.key_usage_summary("k404", ["m1", "m2"])
            self.assertFalse(s404["is_disabled"])
            self.assertEqual(s404["blocked_models_count"], 1)
            self.assertEqual(s404["status_code"], "partial_blocked")

            # 400 soft-cools only that pair with bad_request (NOT disabled=True)
            mgr.apply_http_error(by_key[("k400", "m1")], APIHTTPError(400))
            avail_400 = budget.availability([("k400", "m1", 2000, 2000), ("k400", "m2", 2000, 2000)])
            self.assertFalse(avail_400[0][0])
            self.assertGreater(avail_400[0][1], 500)
            self.assertTrue(avail_400[1][0])

            # 2 distinct keys hitting daily 429 on same model within 5s -> shared_quota_suspected
            mgr2 = APIKeyManager(
                [APIKeySlot("q1", ["gemini-4-helium"]), APIKeySlot("q2", ["gemini-4-helium"])],
                budget=budget,
                rotate_keys=True,
                provider="gemini",
            )
            mgr2.apply_http_error(mgr2.model_configs[0], APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            self.assertFalse(mgr2.shared_quota_suspected)
            mgr2.apply_http_error(mgr2.model_configs[1], APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            self.assertTrue(mgr2.shared_quota_suspected)
            cat, msg, cool = mgr2.diagnose_exhaustion()
            self.assertEqual(cat, "daily_quota")
            self.assertIn("aynı proje/kota", msg)
            self.assertGreater(cool, 20000)

    def test_consecutive_transport_error_fast_fail(self):
        # 4 keys x 5 models = 20 combinations; offline transport error must fast-fail after 4 attempts
        slots = [APIKeySlot(f"k{i}", [f"m{j}" for j in range(5)]) for i in range(4)]
        mgr = APIKeyManager(slots, rotate_keys=True)
        translator = GeminiTranslator(mgr, RateLimiter(120, 0.0))
        calls = {"n": 0}

        async def fail_transport(*args, **kwargs):
            calls["n"] += 1
            raise APITransportError(timed_out=False)

        with patch.object(translator, "_call_gemini", side_effect=fail_transport), \
             patch.object(translator, "_sleep_Responsive", return_value=None):
            with self.assertRaises(APITransportError):
                asyncio.run(translator._translate_chunk([(0, "Hello world")], "wct"))

        self.assertEqual(calls["n"], MAX_CONSECUTIVE_TRANSPORT_ERRORS)

    def test_get_next_async_fails_fast_on_long_daily_quota_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = {"t": datetime(2026, 1, 15, 0, 0, tzinfo=timezone.utc).timestamp()}
            budget = APIBudget(Path(tmp), rpm=120, min_delay=0.0, clock=lambda: now["t"])
            mgr = APIKeyManager(
                [APIKeySlot("k1", ["gemini-4-helium"]), APIKeySlot("k2", ["gemini-4-helium"])],
                budget=budget,
                rotate_keys=True,
                provider="gemini",
            )
            mgr.apply_http_error(mgr.model_configs[0], APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            mgr.apply_http_error(mgr.model_configs[1], APIHTTPError(429, reason="DAILY_QUOTA_EXHAUSTED"))
            with self.assertRaises(AllKeysExhaustedError) as ctx:
                asyncio.run(mgr.get_next_async())
            self.assertEqual(ctx.exception.category, "daily_quota")
            self.assertTrue(ctx.exception.shared_quota_suspected)
            self.assertGreater(ctx.exception.cooldown_seconds, 20000)


class PreflightOutcomeAndBridgeTests(unittest.TestCase):
    def test_preflight_blocks_all_auth_invalid_and_allows_short_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config()
            cfg.models = ["gemini-4-helium"]
            cfg.api_keys = [APIKeyEntry(key="AIzaSyFakeKey00000000001", models=["gemini-4-helium"])]
            budget = APIBudget(root)
            budget.block(cfg.api_keys[0].key, "gemini-4-helium", disabled=True, whole_key=True, reason="auth_invalid")

            res = preflight_api_pool(cfg, root)
            self.assertFalse(res["ok"])
            self.assertEqual(res["category"], "auth_invalid")
            self.assertEqual(res["suggested_action"], "open_settings")

            # Short 45s cooldown is allowed to start
            budget.reenable([(cfg.api_keys[0].key, "gemini-4-helium")], clear_cooldowns=True)
            budget.block(cfg.api_keys[0].key, "gemini-4-helium", seconds=45.0, reason="rpm_limit")
            res_short = preflight_api_pool(cfg, root)
            self.assertTrue(res_short["ok"])
            self.assertIn("beklemede", res_short["message"])

            # Long 2h cooldown is blocked immediately at preflight
            budget.block(cfg.api_keys[0].key, "gemini-4-helium", seconds=7200.0, reason="daily_quota")
            res_long = preflight_api_pool(cfg, root)
            self.assertFalse(res_long["ok"])
            self.assertEqual(res_long["category"], "daily_quota")
            self.assertEqual(res_long["suggested_action"], "reenable_blocks")

    def test_exhausted_0_of_1_never_becomes_completed_100_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bridge = EMTBridge(str(root))
            bridge.session.save_user_api_key("AIzaSyFakeTestKey1234567890")
            bridge.session.save_user_models(["gemini-4-helium"])

            events = []

            class FakeExhaustedPipeline:
                def __init__(self, **kw):
                    self.status_callback = kw["status_callback"]

                async def translate_arc_range(self, **kw):
                    self.status_callback("Tüm anahtarların günlük API kotası doldu.")
                    return TranslationJobOutcome(
                        status="exhausted",
                        completed_chapters=0,
                        total_chapters=1,
                        failed_chapters=1,
                        error_category="daily_quota",
                        error_summary="Tüm anahtarların günlük API kotası doldu. En erken açılma: ~4s 12dk.",
                        suggested_action="reenable_blocks",
                        cooldown_seconds=15120,
                        shared_quota_suspected=True,
                    )

            with patch.object(bridge.session, "create_pipeline", side_effect=lambda **kw: FakeExhaustedPipeline(**kw)):
                raw = bridge.start_translation("syosetu", 10, "1", event_cb=lambda s: events.append(json.loads(s)))
                self.assertTrue(json.loads(raw)["ok"])
                bridge._worker.join(timeout=5)

            fin = next(e for e in events if e["type"] == "finished")
            prog = fin["progress"]
            self.assertEqual(prog["badge"], "KOTA DOLDU")
            self.assertNotEqual(prog["percent"], 100)
            self.assertEqual(prog["outcome"], "exhausted")
            self.assertEqual(prog["error_category"], "daily_quota")
            self.assertTrue(prog["shared_quota_suspected"])
            self.assertIn("4s 12dk", prog["error_summary"])

    def test_partial_range_sets_kismi_badge_without_forcing_100_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bridge = EMTBridge(str(root))
            bridge.session.save_user_api_key("AIzaSyFakeTestKey1234567890")
            bridge.session.save_user_models(["gemini-4-helium"])

            events = []

            class FakePartialPipeline:
                def __init__(self, **kw):
                    self.progress_callback = kw["progress_callback"]

                async def translate_arc_range(self, **kw):
                    self.progress_callback(1, 2, "Bölüm 1 bitti")
                    return TranslationJobOutcome(
                        status="partial",
                        completed_chapters=1,
                        total_chapters=2,
                        failed_chapters=1,
                        error_category="network",
                        error_summary="1/2 bölüm çevrildi; 1 bölüm başarısız: İnternet bağlantısı kurulamadı.",
                        suggested_action="retry",
                    )

            with patch.object(bridge.session, "create_pipeline", side_effect=lambda **kw: FakePartialPipeline(**kw)):
                raw = bridge.start_translation("syosetu", 10, "1-2", event_cb=lambda s: events.append(json.loads(s)))
                self.assertTrue(json.loads(raw)["ok"])
                bridge._worker.join(timeout=5)

            fin = next(e for e in events if e["type"] == "finished")
            prog = fin["progress"]
            self.assertEqual(prog["badge"], "KISMİ")
            self.assertEqual(prog["percent"], 50)
            self.assertEqual(prog["completed_chapters"], 1)
            self.assertEqual(prog["total_chapters"], 2)

    def test_controller_converts_all_keys_exhausted_exception_to_outcome(self):
        captured = []
        ctrl = TranslationController(
            config_provider=lambda: Config(api_keys=[APIKeyEntry(key="k1", models=["m1"])], models=["m1"]),
            pipeline_factory=lambda **kw: type(
                "P",
                (),
                {
                    "translate_arc_range": lambda self, **_: asyncio.sleep(0, result=None)
                    if False
                    else self._raise()
                },
            )(),
            cancel_event=threading.Event(),
            status_callback=lambda *a, **kw: None,
            progress_callback=lambda *a, **kw: None,
            range_callback=lambda *a, **kw: None,
            log_callback=lambda *a, **kw: None,
            release_job=lambda: None,
            on_finished=lambda: None,
            outcome_callback=captured.append,
        )

        # Build clean async raising pipeline
        async def _boom(**_kw):
            raise AllKeysExhaustedError("Anahtarlar geçersiz", category="auth_invalid")

        ctrl.pipeline_factory = lambda **kw: type("P", (), {"translate_arc_range": staticmethod(_boom)})()
        ctrl.run("k1", ["m1"], "syosetu", 10, "1", "1")
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].status, "exhausted")
        self.assertEqual(captured[0].error_category, "auth_invalid")
        self.assertEqual(captured[0].suggested_action, "open_settings")

    def test_bridge_test_api_key_200_401_402_and_network_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bridge = EMTBridge(str(root))
            bridge.session.save_user_api_key("AIzaSyFakeTestKey1234567890")
            bridge.session.save_user_models(["gemini-4-helium"])

            # 401 marks key auth_invalid
            r401 = json.loads(bridge.test_api_key(0, http_request=lambda *a, **kw: (401, {}, b"{}")))
            self.assertTrue(r401["ok"])
            self.assertFalse(r401["valid"])
            self.assertEqual(r401["category"], "auth_invalid")
            snap = json.loads(bridge.get_settings_snapshot())
            self.assertEqual(snap["api_keys"][0]["status_code"], "auth_invalid")

            # Preflight now blocks start_translation without spawning thread
            blocked = json.loads(bridge.start_translation("syosetu", 10, "1"))
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["code"], "api_pool_blocked")
            self.assertEqual(blocked["category"], "auth_invalid")

            # 200 clears stale auth_invalid block and returns valid=True
            r200 = json.loads(bridge.test_api_key(0, http_request=lambda *a, **kw: (200, {}, b"{}")))
            self.assertTrue(r200["ok"])
            self.assertTrue(r200["valid"])
            snap2 = json.loads(bridge.get_settings_snapshot())
            self.assertEqual(snap2["api_keys"][0]["status_code"], "active")

            # 402 marks billing_empty soft cooldown
            r402 = json.loads(bridge.test_api_key(0, http_request=lambda *a, **kw: (402, {}, b"{}")))
            self.assertTrue(r402["ok"])
            self.assertFalse(r402["valid"])
            self.assertEqual(r402["category"], "billing_empty")
            snap3 = json.loads(bridge.get_settings_snapshot())
            self.assertEqual(snap3["api_keys"][0]["status_code"], "billing_empty")

            # Network timeout returns friendly Turkish error
            def boom(*a, **kw):
                raise TimeoutError("timed out")

            r_err = json.loads(bridge.test_api_key(0, http_request=boom))
            self.assertFalse(r_err["ok"])
            self.assertIn("zaman aşımı", r_err["error"].lower())


class TitleRecoveryAndFallbackRegressionTests(unittest.TestCase):
    def test_model_cooldown_error_distinguishes_rpm_limit_from_server_overload(self):
        # In-memory manager (budget=None): RPM 429 vs 503 overload vs recovery
        mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
        pair = mgr.model_configs[0]
        mgr.mark_rate_limited(pair, cooldown=60.0, budget_reason="rpm_limit")
        with self.assertRaises(ModelCooldownError) as rpm_ctx:
            mgr.get_next()
        self.assertEqual(rpm_ctx.exception.category, "rpm_limit")
        cat, msg, action, cool, _ = _classify_translation_exception(rpm_ctx.exception)
        self.assertEqual(cat, "rpm_limit")
        self.assertIn("hız sınırı", msg.lower())
        self.assertEqual(action, "retry")
        self.assertEqual(cool, 60)

        # Recover pair -> record_tokens clears stale memory error reason
        mgr.record_tokens(pair, 10)
        pair._cooldown_until = 0.0
        mgr.mark_model_overloaded("m1", retry_after=30.0, status_code=503)
        with self.assertRaises(ModelCooldownError) as ov_ctx:
            mgr.get_next()
        self.assertEqual(ov_ctx.exception.category, "overloaded")
        cat2, msg2, _, _, _ = _classify_translation_exception(ov_ctx.exception)
        self.assertEqual(cat2, "overloaded")
        self.assertIn("yoğunluk", msg2.lower())

        # Persistent budget manager: RPM 429 keeps rpm_limit category
        with tempfile.TemporaryDirectory() as tmp:
            now = 1793059200.0
            budget = APIBudget(Path(tmp), rpm=60, min_delay=0.0, clock=lambda: now)
            bmgr = APIKeyManager([APIKeySlot("k1", ["m1"])], budget=budget)
            bpair = bmgr.model_configs[0]
            bmgr.apply_http_error(bpair, APIHTTPError(429))
            with self.assertRaises(ModelCooldownError) as brpm_ctx:
                bmgr.get_next()
            self.assertEqual(brpm_ctx.exception.category, "rpm_limit")

        # TITLE_TRANSLATION_FAILED wrapping RPM ModelCooldownError classifies as rpm_limit
        wrapped_rpm = TranslationError(
            "TITLE_TRANSLATION_FAILED",
            "Başlık çevirisi tüm denemelerde başarısız oldu: Tüm zeki modeller hız sınırı beklemesinde (~60s)",
        )
        wcat, _, _, _, _ = _classify_translation_exception(wrapped_rpm)
        self.assertEqual(wcat, "rpm_limit")

    def test_multikey_http_400_fallback_payload_succeeds_without_sibling_abort(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = {"t": 1793059200.0}
            budget = APIBudget(Path(tmp), rpm=120, min_delay=1.5, clock=lambda: now["t"])
            mgr = APIKeyManager(
                [APIKeySlot("kA", ["gemini-4-helium"]), APIKeySlot("kB", ["gemini-4-helium"])],
                budget=budget,
                rotate_keys=True,
            )
            calls = []

            def fake_post(url, params, payload, timeout=90.0):
                calls.append((params["key"], payload))
                if len(calls) == 1:
                    raise APIHTTPError(400)
                return {
                    "candidates": [{"content": {"parts": [{"text": "Ok"}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"totalTokenCount": 5},
                }

            async def fast_sleep(_d, _ev=None):
                now["t"] += 2.0

            client = GeminiClient(mgr, RateLimiter(rpm=120, min_delay=0.0), post=fake_post)
            pair_a = mgr.get_next()
            with patch("src.api_manager.interruptible_sleep", side_effect=fast_sleep):
                resp = asyncio.run(
                    client.generate(pair_a, {"primary": True}, fallback_payload={"fallback": True})
                )
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1], {"primary": True})
            self.assertEqual(calls[1][1], {"fallback": True})
            self.assertEqual(calls[0][0], calls[1][0])
            self.assertIn("candidates", resp)

            # External block/disable MUST still raise APIPairUnavailableError even when allow_sibling_switch=False
            budget.block(pair_a.key, pair_a.model_name, disabled=True, reason="model_not_found")
            with self.assertRaises(APIPairUnavailableError):
                asyncio.run(mgr.acquire_usage(pair_a, allow_sibling_switch=False))

    def test_title_fallback_payload_has_expanded_token_budget(self):
        seen_payloads = []

        def fake_post(url, params, payload, timeout=90.0):
            seen_payloads.append(payload)
            if len(seen_payloads) == 1:
                raise APIHTTPError(400)
            return {
                "candidates": [{"content": {"parts": [{"text": "Arkadaşlar"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"totalTokenCount": 12},
            }

        mgr = APIKeyManager([APIKeySlot("k1", ["gemini-4-helium"])])
        tr = GeminiTranslator(mgr, RateLimiter(rpm=60, min_delay=0.0), post=fake_post, thinking_level="low")
        out = asyncio.run(tr.translate_title("Chapter 1: Friends", source_type="wct", chapter_key="1"))
        self.assertEqual(out, "Bölüm 1: Arkadaşlar")
        self.assertEqual(len(seen_payloads), 2)
        self.assertEqual(seen_payloads[0]["generationConfig"]["maxOutputTokens"], 512)
        self.assertGreaterEqual(seen_payloads[1]["generationConfig"]["maxOutputTokens"], 2048)

    def test_transient_title_failure_recovers_after_paragraphs_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(
                api_keys=[APIKeyEntry(key="k1", models=["gemini-4-helium"])],
                models=["gemini-4-helium"],
                output=OutputConfig(epub_dir=str(root / "epub"), checkpoint_dir=str(root / "cp")),
            )
            pipe = TranslationPipeline(cfg)
            state = pipe.checkpoint.create_state(
                chapter_id="arc7_chapter1",
                paragraphs=["Hello world.", "Second paragraph."],
                chapter_title="Chapter 1: Beginning",
                arc_title="Arc 7",
                arc_number=7,
                source_url="https://example.org/1",
                source_type="wct",
            )
            pipe.checkpoint.save(state)
            pipe.translator = type("T", (), {})()
            pipe.translator.status_callback = None
            pipe.translator.last_title_model = "gemini-4-helium"
            title_waits = []

            async def fake_translate_title(*args, **kwargs):
                title_waits.append(kwargs.get("max_cooldown_wait"))
                if len(title_waits) == 1:
                    raise TranslationError("TITLE_TRANSLATION_FAILED", "Başlık çevirisi başarısız: yoğunluk beklemesinde")
                return "Bölüm 1: Başlangıç"

            async def fake_batch(paragraphs, on_chunk_done=None, **kwargs):
                items = [(i, TranslationResult(p, f"Çeviri {i}", model_used="gemini-4-helium")) for i, p in enumerate(paragraphs)]
                if on_chunk_done:
                    on_chunk_done(items)
                return [r for _, r in items]

            pipe.translator.translate_title = AsyncMock(side_effect=fake_translate_title)
            pipe.translator.translate_batch = AsyncMock(side_effect=fake_batch)
            pipe.translator.extract_new_glossary_terms = AsyncMock(return_value=[])

            with patch("src.pipeline.build_epub_from_state") as build_epub:
                ok = asyncio.run(pipe.translate_chapter(arc_number=7, relative_index=1, source="wct"))
            self.assertTrue(ok)
            build_epub.assert_called_once()
            self.assertEqual(title_waits, [20.0, 70.0])
            restored = pipe.checkpoint.load(state.chapter_id)
            self.assertEqual(restored.title_status, "completed")
            self.assertEqual(restored.text_status, "completed")
            self.assertEqual(restored.translated_chapter_title, "Bölüm 1: Başlangıç")

    def test_title_only_resume_uses_extended_cooldown_wait_and_no_double_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(
                api_keys=[APIKeyEntry(key="k1", models=["gemini-4-helium"])],
                models=["gemini-4-helium"],
                output=OutputConfig(epub_dir=str(root / "epub"), checkpoint_dir=str(root / "cp")),
            )
            pipe = TranslationPipeline(cfg)
            state = pipe.checkpoint.create_state(
                chapter_id="arc7_chapter1",
                paragraphs=["Hello world."],
                chapter_title="Chapter 1: Beginning",
                arc_title="Arc 7",
                arc_number=7,
                source_url="https://example.org/1",
                source_type="wct",
            )
            state.translated_paragraphs = ["Merhaba dünya."]
            state.current_index = 1
            state.text_status = "completed"
            pipe.checkpoint.save(state)
            pipe.translator = type("T", (), {})()
            pipe.translator.status_callback = None
            pipe.translator.last_title_model = ""
            pipe.translator.translate_title = AsyncMock(
                side_effect=TranslationError(
                    "TITLE_TRANSLATION_FAILED",
                    "Başlık çevirisi tüm denemelerde başarısız oldu: Tüm zeki modeller hız sınırı beklemesinde (~60s)",
                )
            )
            pipe.translator.translate_batch = AsyncMock()
            pipe.translator.extract_new_glossary_terms = AsyncMock(return_value=[])

            ok = asyncio.run(pipe.translate_chapter(arc_number=7, relative_index=1, source="wct"))
            self.assertFalse(ok)
            pipe.translator.translate_title.assert_awaited_once()
            self.assertEqual(pipe.translator.translate_title.call_args.kwargs.get("max_cooldown_wait"), 70.0)
            self.assertIsNotNone(pipe._last_chapter_error)
            self.assertEqual(pipe._last_chapter_error[0], "rpm_limit")

    def test_pre_scan_and_extract_glossary_skip_immediately_on_long_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text("{}", encoding="utf-8")
            glossary = Glossary(gpath)
            smart_mgr = APIKeyManager([APIKeySlot("k1", ["gemini-4-helium"])])
            smart_mgr.mark_model_overloaded("gemini-4-helium", retry_after=120.0, status_code=503)
            main_mgr = APIKeyManager([APIKeySlot("k1", ["gemini-3.5-flash-lite"])])
            tr = GeminiTranslator(
                main_mgr,
                RateLimiter(rpm=60, min_delay=0.0),
                glossary=glossary,
                smart_api_manager=smart_mgr,
                post=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Network call forbidden")),
            )
            paras = [
                "Zarestia watched Kararagi calmly.",
                "Zarestia spoke over Kararagi again.",
                "Zarestia vanished from Kararagi.",
            ]
            with patch("src.api_manager.interruptible_sleep", side_effect=AssertionError("Must not sleep on long cooldown")):
                self.assertEqual(asyncio.run(tr.pre_scan_chapter_terms(paras, source_type="wct")), [])
                self.assertEqual(
                    asyncio.run(tr.extract_new_glossary_terms(paras, ["x"] * len(paras), source_type="wct")),
                    [],
                )

    def test_reenable_api_blocks_clears_smart_fallback_models_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bridge = EMTBridge(str(root))
            key = "AIzaSyFakeReenableKey1234567890"
            bridge.session.save_user_api_key(key)
            # Active configured model list has ONLY lite model
            bridge.session.save_user_models(["gemini-3.5-flash-lite"])
            budget = APIBudget(root)
            # Smart fallback model used for titles is blocked in budget
            budget.block(key, "gemini-4-helium", seconds=1800.0, reason="daily_quota")
            self.assertEqual(budget.availability([(key, "gemini-4-helium", 2000, 2000)])[0][0], False)

            res = json.loads(bridge.reenable_api_blocks(clear_cooldowns=True))
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["reopened"], 1)
            self.assertEqual(budget.availability([(key, "gemini-4-helium", 2000, 2000)])[0], (True, 0.0))


if __name__ == "__main__":
    unittest.main()
