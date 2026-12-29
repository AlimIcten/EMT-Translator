"""Tests for witchcult.cc integration in WCTScraper, config migration, and update checks."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.catalog_refresh import fetch_latest_catalogs
from src.config import DEFAULT_WCT_BASE_URL, SourceConfig
from src.config_store import ConfigStore
from src.logger import get_logger
from src.scraper import SyosetuScraper, WCTScraper, extract_syosetu_chapter_key
from src.toc_manager import TOCManager
from src.update_checker import fetch_wct_latest_chapter_sync


WITCHCULT_CC_ARC10_TOC_HTML = """<!DOCTYPE html>
<html>
<head><title>Re:Zero Arc 10 – Witch Cultists</title></head>
<body>
<main>
  <article class="box">
    <a href="/arc/arc-10/prologue-the-fateful-night">Start reading Arc 10</a>
    <ul class="toc-list">
      <li class="side"><a href="/arc/arc-10/prologue-the-fateful-night">Prologue<!-- --> – <!-- -->The Fateful Night</a><span>5 min</span></li>
      <li><a href="/arc/arc-10/chapter-1">Chapter 1<!-- --> – <!-- -->Friends</a><span>26 min</span></li>
      <li><a href="/arc/arc-10/chapter-7">Chapter 7<!-- --> – <!-- -->My Friend</a><span>20 min</span></li>
      <li class="side"><a href="/arc/arc-10/interlude">Interlude I<!-- --> – <!-- -->――Why?</a><span>15 min</span></li>
      <li><a href="/arc/arc-10/chapter-12">Chapter 12<!-- --> – <!-- -->Groan</a><span>18 min</span></li>
      <li class="side"><a href="/arc/arc-10/prologue-white-and-black">Prologue<!-- --> – <!-- -->White and Black</a><span>6 min</span></li>
      <li><a href="/arc/arc-10/chapter-50">Chapter 50<!-- --> – <!-- -->The Chick<span class="ai-tag" title="AI translation">AI</span></a><span>22 min</span></li>
      <li class="side"><a href="/arc/arc-10/curtains-close">Curtains Close<!-- --> – <!-- -->Finale</a><span>10 min</span></li>
      <li class="side"><a href="/arc/arc-10/bonus">Side story<!-- --> – <!-- -->Bonus Booklet</a><span>4 min</span></li>
    </ul>
    <a href="/arc/arc-10/chapter-50">Arc 10, Chapter 50</a>
  </article>
</main>
</body>
</html>
"""

WITCHCULT_CC_CHAPTER_HTML = """<!DOCTYPE html>
<html>
<body>
<main>
  <article class="box chapter">
    <h1 class="post-title">Arc 10<!-- -->, <!-- -->Chapter 50<!-- --> – “<!-- -->The Chick<!-- -->”</h1>
    <div class="credits">
      <p>Translated by Example</p>
    </div>
    <div class="entry">
      <p>1</p>
      <p>Subaru looked around the room and whispered <em>quietly</em> to Emilia.</p>
      <hr/>
      <p>“Let us move forward,” she replied.</p>
    </div>
  </article>
</main>
</body>
</html>
"""

WITCHCULT_CC_PROLOGUE_HTML = """<!DOCTYPE html>
<html>
<body>
<main>
  <article class="box chapter">
    <h1 class="post-title">Arc 10<!-- -->, <!-- -->Prologue<!-- --> – “<!-- -->The Fateful Night<!-- -->”</h1>
    <div class="entry">
      <section>
        <p>First line of the prologue.</p>
        <p>Second line of the prologue.</p>
      </section>
    </div>
  </article>
</main>
</body>
</html>
"""

WITCHCULT_CC_HOME_HTML = """<!DOCTYPE html>
<html>
<body>
  <a href="/arc/arc-1">Arc 1</a>
  <a href="/arc/arc-9">Arc 9</a>
  <a href="/arc/arc-10">Arc 10</a>
</body>
</html>
"""


class WitchcultCCIntegrationTests(unittest.TestCase):
    def test_default_wct_base_url_and_legacy_config_migration(self):
        self.assertEqual(DEFAULT_WCT_BASE_URL, "https://www.witchcult.cc")
        self.assertEqual(SourceConfig().wct_base_url, "https://www.witchcult.cc")
        self.assertEqual(WCTScraper.DEFAULT_BASE_URL, "https://www.witchcult.cc")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"source_settings": {"wct_base_url": "https://witchculttranslation.com"}}),
                encoding="utf-8",
            )
            paths = (root, root, root / "output", root / "checkpoints", root / "logs")
            cfg = ConfigStore(paths, environment={}).get_config()
            self.assertEqual(cfg.source.wct_base_url, "https://www.witchcult.cc")

    def test_arc_toc_url_and_parsing_with_badges_prologues_and_side_stories(self):
        scraper = WCTScraper(delay_between_requests=0)
        self.assertEqual(scraper.arc_toc_url(10), "https://www.witchcult.cc/arc/arc-10")

        legacy = WCTScraper(base_url="https://witchculttranslation.com", delay_between_requests=0)
        self.assertEqual(legacy.arc_toc_url(10), "https://witchculttranslation.com/arc-10/")

        async def run():
            with patch.object(scraper, "_fetch_html", return_value=WITCHCULT_CC_ARC10_TOC_HTML):
                return await scraper.fetch_arc_toc_with_titles(10)

        infos = asyncio.run(run())
        keys = [i.chapter_key for i in infos]
        titles = {i.chapter_key: i.title for i in infos}

        # Side story excluded; mid-arc Prologue placed at 12.5; Curtains Close placed at 50.5; AI badge stripped
        self.assertEqual(keys, ["0", "1", "7", "7.5", "12", "12.5", "50", "50.5"])
        self.assertEqual(titles["0"], "Prologue – The Fateful Night")
        self.assertEqual(titles["12.5"], "Prologue – White and Black")
        self.assertEqual(titles["50"], "Chapter 50: The Chick")
        self.assertEqual(titles["50.5"], "Curtains Close – Finale")

    def test_parse_chapter_html_div_entry_hr_credits_and_section(self):
        scraper = WCTScraper(delay_between_requests=0)
        ch = scraper.parse_chapter_html(
            WITCHCULT_CC_CHAPTER_HTML,
            "https://www.witchcult.cc/arc/arc-10/chapter-50",
            10,
            50,
        )
        self.assertEqual(ch.title, "The Chick")
        self.assertEqual(ch.credits, ["Translated by Example"])
        self.assertEqual(
            ch.paragraphs,
            [
                "1",
                "Subaru looked around the room and whispered *quietly* to Emilia.",
                "* * *",
                "“Let us move forward,” she replied.",
            ],
        )

        pro = scraper.parse_chapter_html(
            WITCHCULT_CC_PROLOGUE_HTML,
            "https://www.witchcult.cc/arc/arc-10/prologue-the-fateful-night",
            10,
            0,
        )
        self.assertEqual(pro.title, "Prologue – The Fateful Night")
        self.assertEqual(pro.paragraphs, ["First line of the prologue.", "Second line of the prologue."])

    def test_fetch_wct_latest_chapter_sync_witchcult_cc(self):
        with patch("src.update_checker._fetch_url_sync", return_value=WITCHCULT_CC_ARC10_TOC_HTML) as mock_fetch:
            latest = fetch_wct_latest_chapter_sync(10, "Mozilla/5.0")
        self.assertEqual(latest, "50.5")
        self.assertEqual(mock_fetch.call_args[0][0], "https://www.witchcult.cc/arc/arc-10")

    def test_catalog_refresh_discovers_witchcult_cc_arc_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = (root, root, root / "output", root / "checkpoints", root / "logs")
            cfg = ConfigStore(paths, environment={}).get_config()

            async def fake_wct_fetch(self_scraper, url):
                if url.rstrip("/") == "https://www.witchcult.cc":
                    return WITCHCULT_CC_HOME_HTML
                if url.endswith("/arc/arc-10"):
                    return WITCHCULT_CC_ARC10_TOC_HTML
                raise AssertionError(f"Unexpected URL: {url}")

            class _FakeServices:
                def __init__(self, r):
                    self.toc = TOCManager(r)
                    self.logger = get_logger()

                def get_toc_manager(self):
                    return self.toc

            services = _FakeServices(root)
            with (
                patch.object(WCTScraper, "_fetch_html", new=fake_wct_fetch),
                patch("src.scraper.SyosetuScraper.get_chapter_list", side_effect=RuntimeError("skip syosetu")),
            ):
                results = asyncio.run(fetch_latest_catalogs(cfg, services=services))

            self.assertIn("wct", results)
            self.assertIn(10, services.toc.get_available_arcs(source="wct"))
            self.assertEqual(len(results["wct"]), 8)

    def test_extract_syosetu_chapter_key_matches_lettered_and_interlude_chapters(self):
        self.assertEqual(extract_syosetu_chapter_key("第七章５４Ｂ　『蒼穹を覆う』"), "54B")
        self.assertEqual(extract_syosetu_chapter_key("第四章１２３Ａ　『腸狩りＶＳ聖域の盾』"), "123A")
        self.assertEqual(extract_syosetu_chapter_key("第四章１２３Ｂ　『水面に映る幸せ』"), "123B")
        self.assertEqual(extract_syosetu_chapter_key("第十章５０　『雛』"), "50")
        self.assertIsNone(extract_syosetu_chapter_key("第十章幕間　『――どうして？』"))

    def test_syosetu_and_witchcult_cc_produce_identical_chapter_keys(self):
        syo_html = """<!DOCTYPE html><html><body>
        <div class="p-eplist">
          <div class="p-eplist__chapter-title">第七章　『狼の国』</div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/1/">第七章プロローグ　『始まり』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/2/">第七章１　『洗礼』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/3/">第七章５０　『五十』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/4/">第七章幕間　『間』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/5/">第七章５４　『Ａ側』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/6/">第七章５４Ｂ　『蒼穹を覆う』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/7/">第七章５９　『五十九』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/8/">第七章幕間　『一』</a></div>
          <div class="p-eplist__sublist"><a class="p-eplist__subtitle" href="/n2267be/9/">第七章終幕　『二』</a></div>
        </div>
        </body></html>"""

        wct_html = """<!DOCTYPE html><html><body>
        <ul class="toc-list">
          <li class="side"><a href="/arc/arc-7/prologue">Prologue – Start</a><span>5 min</span></li>
          <li><a href="/arc/arc-7/chapter-1">Chapter 1 – Baptism</a><span>10 min</span></li>
          <li><a href="/arc/arc-7/chapter-50">Chapter 50 – Fifty</a><span>10 min</span></li>
          <li class="side"><a href="/arc/arc-7/interlude-50">Interlude – Gap</a><span>5 min</span></li>
          <li><a href="/arc/arc-7/chapter-54">Chapter 54 – Side A</a><span>10 min</span></li>
          <li><a href="/arc/arc-7/chapter-54b">Chapter 54B – Covering the Blue Sky</a><span>10 min</span></li>
          <li><a href="/arc/arc-7/chapter-59">Chapter 59 – Fifty-Nine</a><span>10 min</span></li>
          <li class="side"><a href="/arc/arc-7/interlude-59">Interlude I – One</a><span>5 min</span></li>
          <li class="side"><a href="/arc/arc-7/curtains-close">Curtains Close – Two</a><span>5 min</span></li>
        </ul>
        </body></html>"""

        async def run():
            syo = SyosetuScraper(delay_between_requests=0)
            wct = WCTScraper(delay_between_requests=0)
            with patch.object(syo, "_fetch_page", return_value=syo_html):
                syo_list = await syo.get_chapter_list()
            with patch.object(wct, "_fetch_html", return_value=wct_html):
                wct_list = await wct.fetch_arc_toc_with_titles(7)
            return [c.chapter_key for c in syo_list], [c.chapter_key for c in wct_list]

        syo_keys, wct_keys = asyncio.run(run())
        self.assertEqual(syo_keys, ["0", "1", "50", "50.5", "54", "54B", "59", "59.5", "59.6"])
        self.assertEqual(wct_keys, syo_keys)


if __name__ == "__main__":
    unittest.main()
