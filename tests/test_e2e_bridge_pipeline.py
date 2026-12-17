"""End-to-end contract tests wiring real EMTBridge -> TranslationController -> Pipeline -> EPUB -> Reader -> Audit."""

import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from src.android_bridge import EMTBridge
from src.scraper import Chapter, ChapterInfo
from tools.clean_glossary import GLOSSARY_PATH

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class E2EBridgePipelineContractTests(unittest.TestCase):
    def _seed_root(self, root: Path) -> None:
        shutil.copy2(GLOSSARY_PATH, root / "glossary.json")

    def test_full_syosetu_translation_pipeline_to_epub_and_reader_via_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_root(root)
            bridge = EMTBridge(str(root))
            try:
                # Add a dummy API key (HTTP calls are mocked via session.post_json)
                add_res = json.loads(bridge.add_api_key("AIzaSyDummyKeyForOfflineE2ETest0001"))
                self.assertTrue(add_res["ok"])

                events = []
                done_event = threading.Event()

                def on_event(raw_json: str):
                    ev = json.loads(raw_json)
                    events.append(ev)
                    if ev.get("type") == "finished":
                        done_event.set()

                def fake_post(url, headers, payload, timeout=60.0):
                    import re as _re
                    user_text = payload["contents"][0]["parts"][0]["text"]
                    numbered = _re.findall(r"^\[(\d+)\]", user_text, flags=_re.M)
                    if numbered:
                        out = [
                            f"[{num}] Capella Emerada Lugunica ve Reinhard van Astrea karşı karşıya geldi ({num})."
                            for num in numbered
                        ]
                        text = "\n".join(out)
                    elif "başlık" in user_text.lower() or "title" in user_text.lower() or "第十章" in user_text or "割り物" in user_text:
                        text = 'Karışım "Clarissa"'
                    elif '"terms"' in user_text or "terim" in user_text.lower():
                        text = '{"terms": []}'
                    else:
                        text = "Çevrilmiş paragraf."
                    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

                bridge.session.post_json = fake_post

                fake_ch = Chapter(
                    index=810,
                    title="第十章４３　『『割り物』クラリッサ』",
                    arc_title="第十章",
                    arc_number=10,
                    paragraphs=[
                        "カペラ・エメラダ・ルグニカは嗤った。",
                        "ラインハルト・ヴァン・アストレアは静かに剣を構えた。",
                    ],
                    url="https://ncode.syosetu.com/n2267be/810/",
                    chapter_key="43",
                    source_type="syosetu",
                )
                fake_infos = [
                    ChapterInfo(
                        index=810,
                        title=fake_ch.title,
                        url=fake_ch.url,
                        arc_title="第十章",
                        arc_number=10,
                        chapter_key="43",
                    )
                ]

                with (
                    patch("src.scraper.SyosetuScraper.get_chapter_list", return_value=fake_infos),
                    patch("src.scraper.SyosetuScraper.get_chapter_list_for_arc", return_value=fake_infos),
                    patch("src.scraper.SyosetuScraper.get_chapter_content", return_value=fake_ch),
                ):
                    start_res = json.loads(bridge.start_translation("syosetu", 10, "43", event_cb=on_event))
                    self.assertTrue(start_res["ok"], f"start_translation failed: {start_res}")
                    self.assertTrue(done_event.wait(timeout=15.0), "E2E translation timed out")

                fin_events = [e for e in events if e.get("type") == "finished"]
                self.assertEqual(len(fin_events), 1)
                fin_prog = fin_events[0].get("progress", {})
                self.assertEqual(fin_prog.get("badge"), "TAMAMLANDI", f"Translation finished with error: {fin_events[0]}")

                # Verify Library & EPUB 3.0 output & Reader contract
                lib = json.loads(bridge.get_library_entries("completed", ""))
                self.assertTrue(lib["ok"])
                self.assertEqual(lib["completed_count"], 1)
                item = lib["items"][0]
                self.assertTrue(Path(item["epub_path"]).is_file())
                with zipfile.ZipFile(item["epub_path"]) as zf:
                    names = zf.namelist()
                    self.assertIn("mimetype", names)
                    self.assertTrue(any(n.endswith(".xhtml") for n in names))

                reader = json.loads(bridge.get_reader_chapter(item["chapter_id"]))
                self.assertTrue(reader["ok"])
                self.assertGreaterEqual(len(reader["blocks"]), 1)
                # Ensure no raw <<...>> glossary markers leaked into rendered reader text
                for blk in reader["blocks"]:
                    self.assertNotIn("<<", blk)
                    self.assertNotIn(">>", blk)
            finally:
                bridge.close()

    def test_bridge_glossary_audit_and_apply_roundtrip_and_seed_upgrade_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            seed = Path(tmp) / "seed"
            root.mkdir()
            seed.mkdir()
            shutil.copy2(GLOSSARY_PATH, seed / "glossary.json")

            # Simulate an older v2.1.2 install with stale/broken auto-learned user terms
            (root / ".seed_version").write_text("2.1.2", encoding="utf-8")
            (root / "glossary.json").write_text('{"terms": {"Subaru": "Subaru"}}', encoding="utf-8")
            (root / "user_glossary.json").write_text(
                json.dumps(
                    {
                        "<X>家": "Hanedanı",
                        "Feathered Mole": "Kanatlı Ejder",
                        "Deputy Commander": "Tsubay Komutan Yardımcısı",
                        "ManualUserHero": "Özgün Kahraman",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Initializing EMTBridge with a newer seed triggers seed refresh + reconciliation
            import os as _os
            orig_cwd = _os.getcwd()
            bridge = EMTBridge(str(root), assets_root=str(seed))
            try:
                gl_custom = json.loads(bridge.get_glossary_entries("custom", ""))
                self.assertTrue(gl_custom["ok"])
                custom_keys = [it["src"] for it in gl_custom["items"]]
                self.assertEqual(custom_keys, ["ManualUserHero"])

                # Now add a broken term and a typo term, run hybrid audit via bridge, and apply
                (root / "user_glossary.json").write_text(
                    json.dumps(
                        {
                            "<animal>人": "Yarı İnsan",
                            "StrangeRank": "Tsubay Rütbe",
                            "ManualUserHero": "Özgün Kahraman",
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                add_res = json.loads(bridge.add_api_key("AIzaSyDummyKeyForAuditE2E0002"))
                self.assertTrue(add_res["ok"])

                def fake_audit_post(url, headers, payload, timeout=60.0):
                    req = json.loads(payload["contents"][0]["parts"][0]["text"])
                    out = []
                    for it in req:
                        if it["key"] == "StrangeRank":
                            out.append({
                                "id": it["id"],
                                "verdict": "fix",
                                "suggested_tr": "Doğru Rütbe",
                                "reason": "Yazım hatası düzeltildi.",
                            })
                        else:
                            out.append({"id": it["id"], "verdict": "ok", "reason": ""})
                    return {
                        "candidates": [
                            {"content": {"parts": [{"text": json.dumps({"items": out}, ensure_ascii=False)}]}}
                        ]
                    }

                bridge.session.post_json = fake_audit_post

                audit_res = json.loads(bridge.audit_user_glossary())
                self.assertTrue(audit_res["ok"], f"audit failed: {audit_res}")
                self.assertTrue(audit_res["ai_used"])
                self.assertEqual(audit_res["total_checked"], 3)
                by_key = {it["key"]: it for it in audit_res["items"]}
                self.assertEqual(by_key["<animal>人"]["action"], "delete")
                self.assertEqual(by_key["StrangeRank"]["action"], "fix")
                self.assertEqual(by_key["StrangeRank"]["suggested_tr"], "Doğru Rütbe")

                apply_res = json.loads(bridge.apply_glossary_audit(json.dumps(audit_res["items"], ensure_ascii=False)))
                self.assertTrue(apply_res["ok"])
                self.assertEqual(apply_res["deleted"], 1)
                self.assertEqual(apply_res["updated"], 1)

                final_custom = json.loads(bridge.get_glossary_entries("custom", ""))
                final_map = {it["src"]: it["tr"] for it in final_custom["items"]}
                self.assertEqual(
                    final_map,
                    {"ManualUserHero": "Özgün Kahraman", "StrangeRank": "Doğru Rütbe"},
                )
            finally:
                bridge.close()
                _os.chdir(orig_cwd)


if __name__ == "__main__":
    unittest.main()
