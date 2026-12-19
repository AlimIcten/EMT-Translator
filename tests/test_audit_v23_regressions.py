"""Regression tests for v2.3.0 audit fixes: P0/P1 core, glossary, bridge, backup, and diagnostics."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from src.android_bridge import EMTBridge
from src.api_manager import APIKeyManager, APIKeySlot
from src.app_update import AppUpdateManager, ReleaseInfo, validate_github_url
from src.backup_manager import build_diagnostics_text, create_backup_zip, restore_backup_zip
from src.character_voices import build_character_voice_context
from src.config_schema import normalize_settings
from src.exceptions import SecretStorageError
from src.gemini_client import parse_numbered_response
from src.glossary import Glossary, is_valid_glossary_term
from src.glossary_audit import apply_audit_actions, audit_user_glossary
from src.rate_limiter import RateLimiter
from src.scraper import format_fixed_turkish_title


class AuditV23RegressionTests(unittest.TestCase):
    def test_parse_numbered_response_remaps_1_to_k_even_with_overlapping_index(self):
        # P0-1: valid_indices=[2, 5] iken model [1] ve [2] döndürdüğünde 2 çakışsa bile doğru eşlenmeli!
        parsed = parse_numbered_response("[1] İkinci metin\n[2] Beşinci metin", 10, expected_indices=[2, 5])
        self.assertEqual(parsed, {2: "İkinci metin", 5: "Beşinci metin"})

        # TOC senaryosu: valid_indices=[2, 3, 4, 5], model [1..4] döndürdüğünde off-by-one olmamalı
        toc_parsed = parse_numbered_response(
            "[1] Başlık 2\n[2] Başlık 3\n[3] Başlık 4\n[4] Başlık 5",
            5,
            expected_indices=[2, 3, 4, 5],
        )
        self.assertEqual(
            toc_parsed,
            {2: "Başlık 2", 3: "Başlık 3", 4: "Başlık 4", 5: "Başlık 5"},
        )

        # Eksik 1-tabanlı kayma (valid_indices=[2, 3, 5], parsed={1, 2}): yanlış eşleme yerine reddet!
        ambiguous = parse_numbered_response("[1] A\n[2] B", 5, expected_indices=[2, 3, 5])
        self.assertEqual(ambiguous, {})

    def test_katakana_preprocess_does_not_corrupt_mid_word_everyday_katakana(self):
        # P0-2: 2-karakterli katakana karakter adları uzun katakana kelimelerinin ortasını bozmamalı
        with tempfile.TemporaryDirectory() as tmp:
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text(
                json.dumps(
                    {
                        "characters": {
                            "アル": "Al",
                            "レム": "Rem",
                            "ラム": "Ram",
                            "ロイ": "Roy",
                            "ライ": "Rye",
                            "ニコ": "Nico",
                            "イア": "Ia",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            gl = Glossary(str(gpath), user_dir=Path(tmp))
            text = "リアルなヒロインとハーレムとライバルとプログラムとニコニコとファイアボール。アルとレムが笑った。"
            out = gl.pre_process(text, safe_only=True)
            self.assertIn("リアル", out)
            self.assertIn("ヒロイン", out)
            self.assertIn("ハーレム", out)
            self.assertIn("ライバル", out)
            self.assertIn("プログラム", out)
            self.assertIn("ニコニコ", out)
            self.assertIn("ファイアボール", out)
            # Gerçek bağımsız isimler hâlâ eşlenmeli
            self.assertIn("<<Al>>と<<Rem>>が笑った。", out)

    def test_character_voices_al_does_not_trigger_on_al_shamak_and_uses_curated_for_jp_al(self):
        # P2: Al Shamak büyüsü Aldebaran (Al) profilini tetiklememeli; アル küratörlü profili getirmeli
        spell_ctx = build_character_voice_context("Emilia shouted, Al Shamak and Al Goa!")
        self.assertNotIn("Aldebaran", spell_ctx)
        jp_al_ctx = build_character_voice_context("アルは肩をすくめた。")
        self.assertIn("Aldebaran (Al)", jp_al_ctx)

    def test_glossary_strict_auto_false_and_reconcile_preserve_valid_custom_terms(self):
        # P1-9: Kullanıcı eklemesinde / uzlaştırmada geçerli terimler ve kısa katakana takma adları korunmalı
        self.assertTrue(is_valid_glossary_term("死に戻り", "Ölerek Dönüş", strict_auto=False))
        self.assertTrue(is_valid_glossary_term("Ice Brand Arts: Icicle Line", "Buz Damgası: Sarkıt Hattı", strict_auto=False))
        self.assertTrue(is_valid_glossary_term("One Blow, One Hundred Felled", "Tek Darbede Yüz Düşman", strict_auto=False))
        self.assertTrue(is_valid_glossary_term("ロズワール・L・メイザース", "Roswaal L. Mathers", strict_auto=False))

        with tempfile.TemporaryDirectory() as tmp:
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text(
                json.dumps(
                    {
                        "characters": {
                            "カペラ・エメラダ・ルグニカ": "Capella Emerada Lugunica",
                            "ベティー": "Betty",
                        },
                        "terms": {"死に戻り": "Ölerek Dönüş"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ufile = Path(tmp) / "user_glossary.json"
            ufile.write_text(
                json.dumps(
                    {
                        "カペラ・エメラダ・ルグニ": "Capella Emerada Lugunica",  # 12-char truncation -> silinmeli
                        "ベティ": "Betty",  # Kısa takma ad -> silinmemeli
                        "死に戻り": "Ölümden Dönüş",  # Kullanıcının özel çevirisi -> korunmalı
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            gl = Glossary(str(gpath), user_dir=Path(tmp))
            removed = gl.reconcile_user_glossary()
            self.assertEqual(removed, 1)
            self.assertNotIn("カペラ・エメラダ・ルグニ", gl.user_custom_terms)
            self.assertEqual(gl.user_custom_terms.get("ベティ"), "Betty")
            self.assertEqual(gl.user_custom_terms.get("死に戻り"), "Ölümden Dönüş")

            # Türkçe İ araması ve WCT kıvrık apostrof eşleşmesi
            gl.add_user_terms([("Lion's Heart", "İlahi Aslan Kalbi")], strict_auto=False)
            hits = gl.search("ilahi")
            self.assertTrue(any(src == "Lion's Heart" for src, _, _ in hits))
            self.assertIn("Lion's Heart=İlahi Aslan Kalbi", gl.get_compact_context("Regulus used Lion’s Heart."))

    def test_glossary_audit_isolates_batch_ids_and_guards_toctou(self):
        # P1-10: 45 terimde 2. batch 0-tabanlı dönse bile batch 1'in 0. terimini etkilememeli
        with tempfile.TemporaryDirectory() as tmp:
            gpath = Path(tmp) / "glossary.json"
            gpath.write_text('{"characters": {}}', encoding="utf-8")
            user_terms = {f"Term{i:02d}Name": f"Terim {i:02d}" for i in range(45)}
            (Path(tmp) / "user_glossary.json").write_text(json.dumps(user_terms, ensure_ascii=False), encoding="utf-8")
            gl = Glossary(str(gpath), user_dir=Path(tmp))

            batch_calls = []

            def fake_post(_url, _headers, payload, timeout=60.0):
                batch_idx = len(batch_calls)
                batch_calls.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
                if batch_idx == 1:
                    # Batch 2'de yerel id=0 -> Term40Name olmalı, Term00Name değil!
                    body = json.dumps({"items": [{"id": 0, "verdict": "delete", "reason": "batch2"}]})
                else:
                    body = json.dumps({"items": []})
                return {"candidates": [{"content": {"parts": [{"text": body}]}}]}

            mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
            report = asyncio.run(
                audit_user_glossary(gl, api_mgr=mgr, rate_limiter=RateLimiter(rpm=600, min_delay=0.0), post=fake_post)
            )
            self.assertEqual(len(batch_calls), 2)
            self.assertEqual(batch_calls[1][0]["id"], 0)
            self.assertEqual([it.key for it in report.items], ["Term40Name"])

            # TOCTOU: current_tr değişmişse apply_audit_actions atlamalı
            gl.add_user_terms([("Term40Name", "Kullanıcı Düzeltti")], strict_auto=False)
            applied = apply_audit_actions(
                gl, [{"key": "Term40Name", "action": "delete", "current_tr": "Terim 40"}]
            )
            self.assertEqual(applied["deleted"], 0)
            self.assertEqual(applied["skipped"], 1)
            self.assertEqual(gl.user_custom_terms.get("Term40Name"), "Kullanıcı Düzeltti")

    def test_config_schema_accepts_unread_filter_and_gallery_volume_zero(self):
        # P1-5
        norm = normalize_settings({"ui_library_filter": "unread", "ui_gallery_volume": 0})
        self.assertEqual(norm["ui_library_filter"], "unread")
        self.assertIsNone(norm["ui_gallery_volume"])

    def test_keystore_recovery_and_empty_seed_and_dismissed_update_in_bridge(self):
        # P0-3, P0-5, P1-6
        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            empty_seed = Path(tmp) / "empty_seed"
            empty_seed.mkdir(parents=True)
            bridge = EMTBridge(data_root=root, assets_root=empty_seed)
            try:
                # Boş seed dizini .seed_version yazmamalı!
                self.assertFalse((root / ".seed_version").exists())

                # Keystore bozulsa bile bootstrap, settings ve yeni anahtar ekleme kurtarılabilmeli
                with patch.object(bridge.session, "get_config", side_effect=SecretStorageError("Keystore bozuk")):
                    boot = json.loads(bridge.get_bootstrap_state())
                    self.assertTrue(boot["ok"])
                    self.assertIn("Keystore bozuk", boot["secret_storage_error"])
                    snap = json.loads(bridge.get_settings_snapshot())
                    self.assertTrue(snap["ok"])
                    self.assertIn("Keystore bozuk", snap["secret_storage_error"])

                # check_app_update_now dismissed sürümü force=False iken bastırmalı
                fake_res = type(
                    "R",
                    (),
                    {
                        "error": "",
                        "update_available": True,
                        "dismissed": True,
                        "release": ReleaseInfo(
                            tag_name="v9.9.9",
                            version="9.9.9",
                            name="v9.9.9",
                            body="",
                            html_url="https://github.com/AlimIcten/ReZero_APKv3/releases/tag/v9.9.9",
                        ),
                    },
                )()
                with patch.object(bridge.session.get_app_update_manager(), "check_for_update", return_value=fake_res):
                    silent = json.loads(bridge.check_app_update_now(force=False))
                    self.assertTrue(silent["ok"])
                    self.assertFalse(silent["has_update"])
                    self.assertTrue(silent["dismissed"])
                    forced = json.loads(bridge.check_app_update_now(force=True))
                    self.assertTrue(forced["has_update"])
            finally:
                bridge.close()
                os.chdir(orig_cwd)

    def test_app_update_fail_closed_sha256_and_strict_github_hosts(self):
        # P1-7
        with self.assertRaises(ValueError):
            validate_github_url("https://raw.githubusercontent.com/evil/repo/main/a.apk")
        self.assertTrue(validate_github_url("https://objects.githubusercontent.com/test/a.apk"))

        rel = ReleaseInfo(
            tag_name="v9.9.9",
            version="9.9.9",
            name="v9.9.9",
            body="",
            html_url="https://github.com/AlimIcten/ReZero_APKv3/releases/tag/v9.9.9",
            apk_url="https://github.com/AlimIcten/ReZero_APKv3/releases/download/v9.9.9/app.apk",
            apk_name="app.apk",
            sha256_url="https://github.com/AlimIcten/ReZero_APKv3/releases/download/v9.9.9/SHA256SUMS.txt",
        )

        class _FailSumsOpener:
            def open(self, req, timeout=15.0):
                raise OSError("network drop")

        with tempfile.TemporaryDirectory() as tmp:
            mgr = AppUpdateManager(Path(tmp))
            with self.assertRaises(ValueError):
                mgr.download_apk(rel, Path(tmp) / "upd", opener=_FailSumsOpener())

    def test_format_fixed_turkish_title_handles_empty_chapter_key(self):
        self.assertEqual(format_fixed_turkish_title("", "Sadece Başlık"), "Sadece Başlık")

    def test_backup_restore_and_diagnostics_redaction_and_zip_slip_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = Path(tmp) / "src_data"
            dst_root = Path(tmp) / "dst_data"
            (src_root / "checkpoints").mkdir(parents=True)
            (src_root / "logs").mkdir(parents=True)
            (src_root / "user_settings.json").write_text('{"ui_theme": "beatrice"}', encoding="utf-8")
            (src_root / "user_glossary.json").write_text('{"テスト": "Test"}', encoding="utf-8")
            (src_root / "checkpoints" / "arc10_chapter1.json").write_text('{"chapter_id": "arc10_chapter1"}', encoding="utf-8")
            # Sır dosyaları asla yedeğe girmemeli!
            (src_root / "gemini_api_key.enc").write_bytes(b"SECRET_BLOB")
            (src_root / ".env").write_text("GEMINI_API_KEY=AIzaSySecretKey12345678901234567890\n", encoding="utf-8")
            (src_root / "logs" / "crash_last.txt").write_text(
                "Crash with AIzaSySecretKey12345678901234567890 and Authorization: Bearer supersecret\n",
                encoding="utf-8",
            )

            zip_file = Path(tmp) / "backup.zip"
            info = create_backup_zip(src_root, zip_file, include_epubs=False)
            self.assertEqual(info["checkpoint_count"], 1)
            with zipfile.ZipFile(zip_file) as zf:
                names = set(zf.namelist())
                self.assertNotIn("gemini_api_key.enc", names)
                self.assertNotIn(".env", names)
                self.assertIn("backup_manifest.json", names)

            restored = restore_backup_zip(dst_root, zip_file)
            self.assertEqual(restored["restored_checkpoints"], 1)
            self.assertEqual(json.loads((dst_root / "user_settings.json").read_text())["ui_theme"], "beatrice")
            self.assertFalse((dst_root / "gemini_api_key.enc").exists())

            # Zip-slip / izin verilmeyen dosya saldırısı reddedilmeli
            evil_zip = Path(tmp) / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("backup_manifest.json", json.dumps({"schema_version": 1, "files": {"../pwn.txt": {"sha256": "0" * 64}}}))
                zf.writestr("../pwn.txt", "boom")
            with self.assertRaises(ValueError):
                restore_backup_zip(dst_root, evil_zip)

            # Tanılama raporu sırları maskelemeli
            diag = build_diagnostics_text(src_root, device_info={"device": "TestPhone"})
            self.assertNotIn("AIzaSySecretKey12345678901234567890", diag)
            self.assertNotIn("supersecret", diag)
            self.assertIn("<redacted-api-key>", diag)
            self.assertIn("<redacted>", diag)

    def test_restore_backup_rejects_invalid_json_schema_and_duplicate_zip_entries(self):
        import hashlib
        import zipfile
        from src.backup_manager import restore_backup_zip
        from src.exceptions import ConfigValidationError

        def _make_zip(path: Path, entries: list[tuple[str, bytes]]) -> None:
            files_meta = {}
            for name, raw in entries:
                files_meta[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
            manifest = json.dumps({"schema_version": 1, "files": files_meta}).encode("utf-8")
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("backup_manifest.json", manifest)
                for name, raw in entries:
                    zf.writestr(name, raw)

        with tempfile.TemporaryDirectory(prefix="emt-backup-schema-") as tmp:
            dst = Path(tmp) / "dst"
            dst.mkdir()

            bad_settings = Path(tmp) / "bad_settings.zip"
            _make_zip(bad_settings, [("user_settings.json", json.dumps({"ui_theme": "not_a_theme"}).encode("utf-8"))])
            with self.assertRaises((ConfigValidationError, ValueError)):
                restore_backup_zip(dst, bad_settings)
            self.assertFalse((dst / "user_settings.json").exists())

            bad_models = Path(tmp) / "bad_models.zip"
            _make_zip(bad_models, [("user_models.json", json.dumps({"not": "a_list"}).encode("utf-8"))])
            with self.assertRaises((ConfigValidationError, ValueError)):
                restore_backup_zip(dst, bad_models)

            dup_zip = Path(tmp) / "dup.zip"
            payload = json.dumps({"ui_theme": "emilia"}).encode("utf-8")
            _make_zip(dup_zip, [("user_settings.json", payload), ("user_settings.json", payload)])
            with self.assertRaises(ValueError):
                restore_backup_zip(dst, dup_zip)

    def test_omnibus_handles_empty_chapter_key_via_split_chapter_id(self):
        from src.checkpoint import TranslationState
        from src.epub_builder import build_arc_omnibus_epub

        with tempfile.TemporaryDirectory(prefix="emt-omnibus-") as tmp:
            st1 = TranslationState(
                chapter_id="arc10_chapter1",
                source_url="https://example.com/1",
                chapter_title="Chapter 1",
                arc_number=10,
                chapter_key="",
                source_type="syosetu",
                total_paragraphs=1,
                translated_paragraphs=["Birinci paragraf."],
                status="completed",
            )
            st2 = TranslationState(
                chapter_id="arc10_chapter2.5",
                source_url="https://example.com/2.5",
                chapter_title="Chapter 2.5",
                arc_number=0,
                chapter_key="",
                source_type="syosetu",
                total_paragraphs=1,
                translated_paragraphs=["İkinci buçuk paragraf."],
                status="completed",
            )
            wrong_arc = TranslationState(
                chapter_id="arc9_chapter1",
                source_url="https://example.com/arc9/1",
                chapter_title="Arc 9 Chapter 1",
                arc_number=0,
                chapter_key="",
                source_type="syosetu",
                total_paragraphs=1,
                translated_paragraphs=["Yanlış arc paragrafı."],
                status="completed",
            )
            out_epub = build_arc_omnibus_epub(
                [st2, wrong_arc, st1],
                output_dir=tmp,
                arc_number=10,
                source_type="syosetu",
            )
            self.assertTrue(Path(out_epub).is_file())

    def test_ack_new_chapter_notifications_drains_release_tracker_outbox(self):
        from src.android_bridge import EMTBridge
        from src.release_tracker import ReleaseTracker

        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory(prefix="emt-ack-") as tmp:
            root = Path(tmp) / "data"
            seed = Path(tmp) / "seed"
            root.mkdir()
            seed.mkdir()
            tracker = ReleaseTracker(root)
            tracker.observe({"wct": (10, ["1"]), "syosetu": (10, ["1"])}, now=100)
            tracker.observe({"wct": (10, ["1", "2"]), "syosetu": (10, ["1", "2"])}, now=200)
            self.assertEqual(len(tracker.pending()), 2)

            try:
                bridge = EMTBridge(str(root), str(seed))
                res1 = json.loads(bridge.ack_new_chapter_notifications())
                self.assertTrue(res1["ok"], res1)
                self.assertEqual(res1["acked"], 2)
                self.assertEqual(tracker.pending(), [])

                res2 = json.loads(bridge.ack_new_chapter_notifications())
                self.assertTrue(res2["ok"], res2)
                self.assertEqual(res2["acked"], 0)
            finally:
                os.chdir(orig_cwd)


if __name__ == "__main__":
    unittest.main()
