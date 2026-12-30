"""Regression tests for the ReZero_APKv3 (EMT-Translator) technical audit fixes."""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import ssl
import tempfile
import threading
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from src.android_bridge import EMTBridge, _MAX_EPUB_OPF_BYTES, _read_epub_title
from src.api_budget import APIBudget
from src.api_manager import APIKeyManager, APIKeySlot
from src.backup_manager import create_backup_zip, restore_backup_zip
from src.exceptions import (
    AllKeysExhaustedError,
    APIBudgetError,
    APIPairUnavailableError,
    EmptyResponseError,
)
from src.glossary_audit import _call_gemini_audit_batch, _find_related_base_terms
from src.glossary_sync import GlossarySyncManager
from src import http_pool
from src.read_status import ReadStatusStore
from src.scraper import ChapterInfo
from src.toc_manager import TOCManager
from src.wct_mos import _SafeWctMosRedirectHandler, fetch_wct_mos_html, validate_wct_mos_url


class AuditRemediationTests(unittest.TestCase):
    def test_multi_key_global_delay_waits_instead_of_raising_pair_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [1000.0]

            def clock():
                return now[0]

            budget = APIBudget(Path(tmp), clock=clock, rpm=12, min_delay=2.0)
            mgr = APIKeyManager(
                [
                    APIKeySlot(key="key-one-aaaa", models=["gemini-2.5-flash"]),
                    APIKeySlot(key="key-two-bbbb", models=["gemini-2.5-flash"]),
                ],
                budget=budget,
            )

            async def fake_sleep(seconds, cancel_event=None):
                now[0] += seconds

            async def run():
                with mock.patch("src.api_manager.interruptible_sleep", side_effect=fake_sleep):
                    c1 = await mgr.get_next_async()
                    att1 = await mgr.acquire_usage(c1)
                    self.assertIsNotNone(att1)
                    # Sibling key bypasses Key 1's per-key delay and dispatches immediately.
                    c2 = await mgr.get_next_async()
                    att2 = await mgr.acquire_usage(c2)
                    self.assertIsNotNone(att2)
                    self.assertNotEqual(c1.key, c2.key)
                    self.assertEqual(now[0], 1000.0)
                    # Now BOTH keys are inside their own 0.5s per-pair delay; wait cleanly instead of raising APIPairUnavailableError.
                    c3 = await mgr.get_next_async()
                    att3 = await mgr.acquire_usage(c3)
                    self.assertIsNotNone(att3)
                    self.assertGreaterEqual(now[0], 1000.5)

            asyncio.run(run())

    def test_multi_key_still_rotates_when_own_pair_rpm_is_exhausted(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [2000.0]

            def clock():
                return now[0]

            budget = APIBudget(Path(tmp), clock=clock, rpm=100, min_delay=0.0)
            mgr = APIKeyManager(
                [
                    APIKeySlot(key="key-one-aaaa", models=["gemini-2.5-pro"]),  # default pair_rpm=5
                    APIKeySlot(key="key-two-bbbb", models=["gemini-2.5-pro"]),
                ],
                budget=budget,
            )
            first_cfg = mgr.model_configs[0]
            # Fill first_cfg's own 5 RPM window
            for _ in range(5):
                att, _, _ = budget.reserve(first_cfg.key, first_cfg.model_name, 2000, 2000, pair_rpm=5)
                self.assertIsNotNone(att)

            with self.assertRaises(APIPairUnavailableError):
                asyncio.run(mgr.acquire_usage(first_cfg))

    def test_toc_merge_catalog_preserves_title_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            toc = TOCManager(Path(tmp))
            toc.set_translated_title(
                "syosetu",
                10,
                "1",
                "Yeni Başlangıç",
                original_title="新しい始まり",
                title_model="gemini-2.5-pro",
            )
            asyncio.run(
                toc.merge_catalog(
                    "syosetu",
                    10,
                    [
                        ChapterInfo(
                            index=1,
                            title="新しい始まり",
                            url="https://ncode.syosetu.com/n2267be/1/",
                            arc_number=10,
                            update_date="2026-01-01",
                            chapter_key="1",
                        )
                    ],
                )
            )
            smart = toc.get_smart_translated_title("syosetu", 10, "1")
            self.assertIn("Yeni Başlangıç", smart)

            # Original title change must clear both translated title and title_model
            asyncio.run(
                toc.merge_catalog(
                    "syosetu",
                    10,
                    [
                        ChapterInfo(
                            index=1,
                            title="改訂タイトル",
                            url="https://ncode.syosetu.com/n2267be/1/",
                            arc_number=10,
                            update_date="2026-01-02",
                            chapter_key="1",
                        )
                    ],
                )
            )
            self.assertEqual(toc.get_smart_translated_title("syosetu", 10, "1"), "")

    def test_backup_restore_validates_resume_cursor_and_glossary_sync_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst = root / "dst"
            dst.mkdir()

            def make_zip(filename: str, content: bytes) -> Path:
                zp = root / f"bad_{filename.replace('/', '_')}.zip"
                manifest = {
                    "schema_version": 1,
                    "app_version": "2.5.2",
                    "files": {
                        filename: {
                            "sha256": hashlib.sha256(content).hexdigest(),
                            "size": len(content),
                        }
                    },
                }
                with zipfile.ZipFile(zp, "w") as zf:
                    zf.writestr("backup_manifest.json", json.dumps(manifest))
                    zf.writestr(filename, content)
                return zp

            bad_resume = make_zip("resume_cursor.json", b"{}")
            with self.assertRaises(ValueError):
                restore_backup_zip(dst, bad_resume)

            bad_sync = make_zip("glossary_sync_state.json", json.dumps({"schema_version": 999}).encode())
            with self.assertRaises(ValueError):
                restore_backup_zip(dst, bad_sync)

            bad_cp = make_zip(
                "checkpoints/arc10_ch1.json",
                json.dumps({"chapter_id": "arc10_ch1", "original_paragraphs": "not-a-list"}).encode(),
            )
            with self.assertRaises(ValueError):
                restore_backup_zip(dst, bad_cp)

            # Ensure bridge rejects restore while translation_lock is held
            bridge = EMTBridge(str(dst))
            try:
                good_src = root / "src"
                good_src.mkdir()
                (good_src / "user_settings.json").write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
                good_zip = root / "good.zip"
                create_backup_zip(good_src, good_zip)
                self.assertTrue(bridge.session.translation_lock.acquire(blocking=False))
                try:
                    res = json.loads(bridge.restore_backup_archive(str(good_zip)))
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["code"], "busy")
                finally:
                    bridge.session.translation_lock.release()
            finally:
                bridge.close()

    def test_read_status_snapshot_reads_state_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReadStatusStore(Path(tmp))
            store.set_read("arc10_1", True)
            store.set_position("arc10_1", block_index=5, progress=0.42)
            with mock.patch.object(store._state, "read", wraps=store._state.read) as spy:
                read_ids, positions = store.snapshot()
                self.assertEqual(spy.call_count, 1)
            self.assertIn("arc10_1", read_ids)
            self.assertAlmostEqual(float(positions["arc10_1"]["progress"]), 0.42, places=2)

    def test_wct_mos_url_and_redirect_validation(self):
        self.assertTrue(validate_wct_mos_url("https://docs.google.com/document/d/e/abc/pub").startswith("https://"))
        self.assertTrue(
            validate_wct_mos_url("https://doc-00-00-docs.googleusercontent.com/docs/securesc/x").startswith("https://")
        )
        for bad in (
            "http://docs.google.com/document/d/e/abc/pub",
            "https://evil.example.com/mos",
            "https://docs.google.com.evil.com/mos",
            "file:///etc/passwd",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_wct_mos_url(bad)
                with self.assertRaises(ValueError):
                    fetch_wct_mos_html(url=bad)

        handler = _SafeWctMosRedirectHandler()
        req = mock.MagicMock()
        with self.assertRaises(ValueError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/internal")

    def test_read_epub_title_rejects_oversized_opf(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / "oversized.epub"
            huge_opf = b"<package><title>" + (b"A" * (_MAX_EPUB_OPF_BYTES + 128)) + b"</title></package>"
            with zipfile.ZipFile(epub, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("content.opf", huge_opf)
            self.assertEqual(_read_epub_title(epub), "")

    def test_glossary_audit_and_sync_do_not_swallow_budget_or_exhausted_and_failover_models(self):
        class _FakeMgr:
            def __init__(self, models):
                self.model_configs = [SimpleNamespace(model_name=m) for m in models]
                self.excluded_seen = []

            async def get_next_async(self, is_fallback=False, cancel_event=None, exclude_models=None):
                self.excluded_seen.append(set(exclude_models or ()))
                for cfg in self.model_configs:
                    if not exclude_models or cfg.model_name not in exclude_models:
                        return cfg
                return self.model_configs[0]

        class _BudgetFailClient:
            def __init__(self):
                self.calls = 0

            async def generate(self, *args, **kwargs):
                self.calls += 1
                raise APIBudgetError("corrupt budget")

        # 1. APIBudgetError must fail immediately without retry
        c1 = _BudgetFailClient()
        with self.assertRaises(APIBudgetError):
            asyncio.run(_call_gemini_audit_batch(c1, _FakeMgr(["m1", "m2"]), [{"id": 0}], None))
        self.assertEqual(c1.calls, 1)

        # 2. AllKeysExhaustedError in glossary_sync must fail immediately without retry
        class _ExhaustedClient:
            def __init__(self):
                self.calls = 0

            async def generate(self, *args, **kwargs):
                self.calls += 1
                raise AllKeysExhaustedError("exhausted")

        c2 = _ExhaustedClient()
        sync_mgr = GlossarySyncManager.__new__(GlossarySyncManager)
        with self.assertRaises(AllKeysExhaustedError):
            asyncio.run(
                sync_mgr._generate_with_retry(
                    client=c2,
                    api_mgr=_FakeMgr(["m1", "m2"]),
                    payload={},
                    fallback_payload={},
                    cancel_event=None,
                )
            )
        self.assertEqual(c2.calls, 1)

        # 3. Model failover via exclude_models on EmptyResponseError
        class _FailoverClient:
            def __init__(self):
                self.models_called = []

            async def generate(self, key_cfg, *args, **kwargs):
                self.models_called.append(key_cfg.model_name)
                if key_cfg.model_name == "m1":
                    raise EmptyResponseError("empty")
                return {"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}

        c3 = _FailoverClient()
        mgr3 = _FakeMgr(["m1", "m2"])
        res = asyncio.run(_call_gemini_audit_batch(c3, mgr3, [{"id": 0}], None))
        self.assertEqual(res, [])
        self.assertEqual(c3.models_called, ["m1", "m2"])
        self.assertIn({"m1"}, mgr3.excluded_seen)

        # 4. Pre-normalized 4-tuple base_items works identically
        related = _find_related_base_terms("Cor Leonis", "Cor Leonis", [("Cor Leonis II", "Aslan Kalbi", "cor leonis ii", "aslan kalbi")])
        self.assertEqual(related, ["Cor Leonis II=Aslan Kalbi"])

    def test_http_pool_tls13_ticket_and_reused_post_stale_retry(self):
        # 1. TLS 1.3 post-handshake ticket (SSLWantReadError on non-blocking recv) keeps socket usable
        fake_ssl = mock.MagicMock(spec=ssl.SSLSocket)
        fake_ssl.gettimeout.return_value = 30.0
        fake_ssl.recv.side_effect = ssl.SSLWantReadError()
        self.assertTrue(http_pool._drain_tls_post_handshake(fake_ssl))
        fake_ssl.settimeout.assert_any_call(0.0)
        fake_ssl.settimeout.assert_any_call(30.0)

        # EOF closes socket
        fake_ssl_eof = mock.MagicMock(spec=ssl.SSLSocket)
        fake_ssl_eof.gettimeout.return_value = 30.0
        fake_ssl_eof.recv.return_value = b""
        self.assertFalse(http_pool._drain_tls_post_handshake(fake_ssl_eof))

        # 2. Reused pooled connection failing with RemoteDisconnected on POST retries once on fresh connection
        stale = mock.Mock()
        stale._emt_reused = True
        stale.getresponse.side_effect = http.client.RemoteDisconnected("closed")

        fresh = mock.Mock()
        fresh._emt_reused = False
        resp = fresh.getresponse.return_value
        resp.status = 200
        resp.getheaders.return_value = []
        resp.read.return_value = b'{"ok":true}'
        resp.will_close = False

        with mock.patch.object(http_pool, "_acquire_conn", side_effect=[stale, fresh]), mock.patch.dict(
            http_pool._CONN_POOL, {}, clear=True
        ):
            status, _, data = http_pool.pooled_request_bytes("POST", "https://example.org/gen", {}, body=b"{}")
        self.assertEqual(status, 200)
        self.assertEqual(data, b'{"ok":true}')
        stale.close.assert_called_once()

    def test_api_budget_keys_usage_summaries_reads_once_for_multiple_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            budget = APIBudget(Path(tmp))
            with mock.patch.object(budget, "_transaction", wraps=budget._transaction) as spy:
                out = budget.keys_usage_summaries(["k1", "k2", "k3", "k4", "k5"], ["m1"])
                self.assertEqual(spy.call_count, 1)
            self.assertEqual(len(out), 5)


if __name__ == "__main__":
    unittest.main()
