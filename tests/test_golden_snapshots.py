"""Golden snapshot tests using realistic messy WCT MoS, Syosetu JP, and WCT EN HTML."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from src.glossary import Glossary, is_valid_glossary_term
from src.scraper import SyosetuScraper, WCTScraper, format_fixed_turkish_title, strip_raw_title_prefix
from src.translation_qa import normalize_turkish_punctuation
from src.wct_mos import (
    compare_mos_with_glossary,
    parse_wct_character_index,
    parse_wct_mos_html,
    split_mos_variants,
)
from tools.clean_glossary import GLOSSARY_PATH

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class GoldenSnapshotTests(unittest.TestCase):
    def test_wct_mos_golden_snapshot_produces_zero_template_split_or_apostrophe_leaks(self):
        raw_html = (FIXTURES_DIR / "wct_mos_snapshot.html").read_text(encoding="utf-8")
        entries = parse_wct_mos_html(raw_html)
        self.assertGreaterEqual(len(entries), 15)

        prod_glossary = json.loads(GLOSSARY_PATH.read_text(encoding="utf-8"))
        report = compare_mos_with_glossary(entries, prod_glossary)

        # Must have zero JP<->EN conflicts on all canonical entries in the snapshot
        self.assertEqual(report["conflicts_count"], 0, f"Unexpected MoS conflicts: {report['conflicts']}")

        # Inspect every bridge and missing item for template/split/slash/curly-apostrophe leaks
        all_candidates = []
        for bucket in ("bridge_add_jp", "bridge_add_en"):
            for item in report[bucket]:
                all_candidates.append(item["add_key"])
        for item in report["missing_both"]:
            all_candidates.extend(split_mos_variants(item["jp"]))
            all_candidates.extend(split_mos_variants(item["en"]))

        for key in all_candidates:
            self.assertNotIn("<", key, f"Template leaked: {key}")
            self.assertNotIn(">", key, f"Template leaked: {key}")
            self.assertNotIn("/", key, f"Unsplit slash leaked: {key}")
            self.assertNotIn("’", key, f"Curly apostrophe leaked: {key}")
            self.assertNotIn(key, {"One Blow", "One Hundred Felled"}, f"Comma phrase split: {key}")
            self.assertNotEqual(key, "Humans or the human race")

        # Verify key bridge/matched invariants on production glossary
        self.assertNotIn("One Blow", all_candidates)
        self.assertNotIn("Dragon’s Blood", all_candidates)
        self.assertNotIn("Witch’s Scent", all_candidates)

        # Verify Character Index filters out WIP placeholder
        voices = parse_wct_character_index(raw_html)
        voice_names = [v.name for v in voices]
        self.assertIn("Beatrice", voice_names)
        self.assertNotIn("Placeholder", voice_names)

    def test_syosetu_golden_snapshot_preprocessing_and_title_qa(self):
        html = (FIXTURES_DIR / "syosetu_chapter_snapshot.html").read_text(encoding="utf-8")

        class _FakeSyosetu(SyosetuScraper):
            async def _fetch_page(self, url: str) -> str:
                return html

        scraper = _FakeSyosetu()
        chapter = asyncio.run(scraper.get_chapter_content(810))
        self.assertEqual(len(chapter.paragraphs), 6)
        self.assertIn("割り物", chapter.title)

        # Nested Japanese quotes must peel cleanly without leftover broken brackets
        stripped = strip_raw_title_prefix(chapter.title)
        self.assertNotIn("第十章", stripped)
        fixed_title = format_fixed_turkish_title("43", 'Karışım "Clarissa"』')
        self.assertNotIn("』", fixed_title)
        self.assertEqual(fixed_title, "Bölüm 43: Karışım Clarissa")

        # Production glossary safe pre_process must tag full names cleanly and NEVER break アル・シャマク
        with tempfile.TemporaryDirectory() as tmp:
            gl = Glossary(str(GLOSSARY_PATH), user_dir=Path(tmp), lazy_patterns=False)
            p1 = gl.pre_process(chapter.paragraphs[0], safe_only=True)
            self.assertIn("<<Capella Emerada Lugunica>>", p1)
            self.assertEqual(gl.post_process(p1).count("<<"), 0)

            p2 = gl.pre_process(chapter.paragraphs[1], safe_only=True)
            self.assertIn("<<Al Shamac>>", p2)
            self.assertNotIn("<<Al>>・", p2)

            p3 = gl.pre_process(chapter.paragraphs[2], safe_only=True)
            self.assertIn("<<Beatrice>>", p3)
            self.assertIn("<<Betty>>", p3)

            p5 = gl.pre_process(chapter.paragraphs[4], safe_only=True)
            self.assertIn("<<Reinhard van Astrea>>", p5)
            self.assertIn("<<Fillole Lugunica>>", p5)
            self.assertIn("<<Kugelschreiber Kalesi>>", p5)

            # Compact context must surface corrected canonical terms (Sırttan Bıçaklayan, Gök Kontrol Küresi)
            full_text = "\n".join(chapter.paragraphs)
            ctx = gl.get_compact_context(full_text, max_terms=40)
            self.assertIn("背剣者=Sırttan Bıçaklayan", ctx)
            self.assertIn("制天球=Gök Kontrol Küresi", ctx)

        # Turkish punctuation normalization must clean Japanese quotes and double dashes
        norm = normalize_turkish_punctuation("「――なるほど、Arbalest――'in yolu」")
        self.assertNotIn("「", norm)
        self.assertNotIn("」", norm)
        self.assertNotIn("――", norm)

    def test_wct_golden_snapshot_parsing_and_glossary_context(self):
        html = (FIXTURES_DIR / "wct_chapter_snapshot.html").read_text(encoding="utf-8")
        scraper = WCTScraper()
        chapter = scraper.parse_chapter_html(
            html,
            url="https://witchculttranslation.com/arc-10-chapter-43/",
            arc_number=10,
            chapter_number=43,
        )
        self.assertGreaterEqual(len(chapter.paragraphs), 4)

        with tempfile.TemporaryDirectory() as tmp:
            gl = Glossary(str(GLOSSARY_PATH), user_dir=Path(tmp), lazy_patterns=False)
            combined = "\n".join(chapter.paragraphs)
            ctx = gl.get_compact_context(combined, max_terms=40)
            # Corrected terms must match; dangerous "Blink" must NOT trigger on "In a blink of an eye"
            self.assertIn("Arbalest Iscar=Arbalest Iscar", ctx)
            self.assertIn("Backstabber=Sırttan Bıçaklayan", ctx)
            self.assertIn("Feathered Mole=Kanatlı Köstebek", ctx)
            self.assertIn("Scorching Lady=Kavurucu Leydi", ctx)
            self.assertIn("One Blow, One Hundred Felled=Tek Darbede Yüz Düşman", ctx)
            self.assertNotIn("Blink=", ctx)
            self.assertFalse(is_valid_glossary_term("Blink", "Kısa Mesafe Işınlanma", strict_auto=True))


if __name__ == "__main__":
    unittest.main()
