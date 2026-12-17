"""Unit tests for the hybrid (deterministic + Gemini) custom glossary audit engine."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from src.api_manager import APIKeyManager, APIKeySlot
from src.glossary import Glossary
from src.glossary_audit import apply_audit_actions, audit_user_glossary
from src.rate_limiter import RateLimiter
from tools.clean_glossary import GLOSSARY_PATH


class GlossaryAuditTests(unittest.TestCase):
    def _make_glossary(self, tmp: str, user_terms: dict) -> Glossary:
        ufile = Path(tmp) / "user_glossary.json"
        ufile.write_text(json.dumps(user_terms, ensure_ascii=False, indent=2), encoding="utf-8")
        return Glossary(str(GLOSSARY_PATH), user_dir=Path(tmp), lazy_patterns=True)

    def test_empty_user_glossary_returns_clean_without_calling_ai(self):
        called = []

        def fake_post(*args, **kwargs):
            called.append(True)
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            gl = self._make_glossary(tmp, {})
            mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
            report = asyncio.run(
                audit_user_glossary(
                    gl,
                    api_mgr=mgr,
                    rate_limiter=RateLimiter(rpm=600, min_delay=0.0),
                    post=fake_post,
                )
            )
            self.assertEqual(report.total_checked, 0)
            self.assertEqual(report.clean_count, 0)
            self.assertEqual(report.items, [])
            self.assertFalse(report.ai_used)
            self.assertEqual(called, [])

    def test_hybrid_audit_combines_deterministic_and_ai_verdicts_and_filters_bad_suggestions(self):
        captured_payloads = []

        def fake_post(url, headers, payload, timeout=60.0):
            captured_payloads.append(payload)
            req_items = json.loads(payload["contents"][0]["parts"][0]["text"])
            out = []
            for item in req_items:
                k = item["key"]
                if k == "WeirdTerm":
                    out.append({
                        "id": item["id"],
                        "verdict": "fix",
                        "suggested_tr": "Doğru Terim",
                        "reason": "Yazım hatası düzeltildi.",
                    })
                elif k == "RiskyNoise":
                    out.append({
                        "id": item["id"],
                        "verdict": "delete",
                        "reason": "Sıradan günlük kelime.",
                    })
                elif k == "BadFixCandidate":
                    # Invalid CJK target must be filtered out safely
                    out.append({
                        "id": item["id"],
                        "verdict": "fix",
                        "suggested_tr": "テスト無効",
                        "reason": "Hatalı öneri",
                    })
                else:
                    out.append({"id": item["id"], "verdict": "ok", "reason": ""})
            body = json.dumps({"items": out}, ensure_ascii=False)
            return {"candidates": [{"content": {"parts": [{"text": body}]}}]}

        with tempfile.TemporaryDirectory() as tmp:
            gl = self._make_glossary(
                tmp,
                {
                    "<X>家": "Hanedanı",  # deterministic delete (template)
                    "アル・": "Al",  # deterministic delete (invalid trailing dot)
                    "カペラ・エメラダ・ルグニ": "Capella Emerada Lugunica",  # deterministic delete (truncated)
                    "Dragon’s Blood": "Ejderha Kanı",  # deterministic delete (curly dup of base)
                    "Louis": "Louis",  # deterministic delete (exact dup of base)
                    "WeirdTerm": "Tsubay Terim",  # AI fix
                    "RiskyNoise": "Sıradan",  # AI delete
                    "BadFixCandidate": "İyi Çeviri",  # AI invalid fix -> filtered out as ok
                    "ValidCustomHero": "Geçerli Özel Kahraman",  # AI ok
                },
            )
            mgr = APIKeyManager([APIKeySlot("k1", ["m1"])])
            report = asyncio.run(
                audit_user_glossary(
                    gl,
                    api_mgr=mgr,
                    rate_limiter=RateLimiter(rpm=600, min_delay=0.0),
                    post=fake_post,
                )
            )
            self.assertEqual(report.total_checked, 9)
            self.assertTrue(report.ai_used)
            self.assertEqual(len(captured_payloads), 1)
            by_key = {it.key: it for it in report.items}
            # Deterministic findings
            for dk in ("<X>家", "アル・", "カペラ・エメラダ・ルグニ", "Dragon’s Blood", "Louis"):
                self.assertIn(dk, by_key)
                self.assertEqual(by_key[dk].action, "delete")
                self.assertEqual(by_key[dk].source, "deterministic")
            # AI findings
            self.assertEqual(by_key["WeirdTerm"].action, "fix")
            self.assertEqual(by_key["WeirdTerm"].suggested_tr, "Doğru Terim")
            self.assertEqual(by_key["WeirdTerm"].source, "ai")
            self.assertEqual(by_key["RiskyNoise"].action, "delete")
            self.assertEqual(by_key["RiskyNoise"].source, "ai")
            # Filtered bad fix & clean item not flagged
            self.assertNotIn("BadFixCandidate", by_key)
            self.assertNotIn("ValidCustomHero", by_key)
            self.assertEqual(report.clean_count, 2)

    def test_offline_or_missing_api_key_still_returns_deterministic_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            gl = self._make_glossary(
                tmp,
                {
                    "<animal>人": "Yarı İnsan",
                    "CustomGood": "Özgün Çeviri",
                },
            )
            report = asyncio.run(audit_user_glossary(gl, api_mgr=None, rate_limiter=None))
            self.assertFalse(report.ai_used)
            self.assertTrue(report.ai_note)
            self.assertEqual(len(report.items), 1)
            self.assertEqual(report.items[0].key, "<animal>人")
            self.assertEqual(report.items[0].action, "delete")

    def test_apply_audit_actions_updates_and_deletes_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            gl = self._make_glossary(
                tmp,
                {
                    "<X>家": "Hanedanı",
                    "WeirdTerm": "Tsubay Terim",
                    "KeepMe": "Dokunma",
                },
            )
            res = apply_audit_actions(
                gl,
                [
                    {"key": "<X>家", "action": "delete"},
                    {"key": "WeirdTerm", "action": "fix", "suggested_tr": "Doğru Terim"},
                    {"key": "NonExistent", "action": "delete"},
                    {"key": "KeepMe", "action": "fix", "suggested_tr": "テスト無効"},
                ],
            )
            self.assertEqual(res["deleted"], 1)
            self.assertEqual(res["updated"], 1)
            self.assertEqual(res["skipped"], 2)
            # Verify persisted on disk
            reloaded = Glossary(str(GLOSSARY_PATH), user_dir=Path(tmp), lazy_patterns=True)
            self.assertNotIn("<X>家", reloaded.user_custom_terms)
            self.assertEqual(reloaded.user_custom_terms.get("WeirdTerm"), "Doğru Terim")
            self.assertEqual(reloaded.user_custom_terms.get("KeepMe"), "Dokunma")


if __name__ == "__main__":
    unittest.main()
