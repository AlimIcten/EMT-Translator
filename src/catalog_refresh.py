"""Bridge the sync update service to complete async source catalogs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor

from .exceptions import TranslationCancelledError
from .config import get_platform_paths
from .logger import get_logger
from .toc_manager import TOCManager


def refresh_catalogs_sync(config, arc_number, cancel_event=None, *, services=None):
    async def refresh():
        manager = services.get_toc_manager() if services is not None else TOCManager(get_platform_paths()[1])
        results = {}
        for source in ('wct', 'syosetu'):
            try:
                if cancel_event is None:
                    await manager.fetch_and_merge_toc(source, arc_number, config)
                else:
                    await manager.fetch_and_merge_toc(source, arc_number, config, cancel_event=cancel_event)
                results[source] = manager.get_cached_entries(source, arc_number)
            except TranslationCancelledError:
                raise
            except Exception as exc:
                (services.logger if services is not None else get_logger()).debug('Tam fihrist yenilenemedi (%s, Arc %s): %s', source, arc_number, exc)
        return results

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(refresh())
    # The public sync checker is also used by callers already in an event loop.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(lambda: asyncio.run(refresh())).result()


def run_sync(function):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(function())
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(lambda: asyncio.run(function())).result()


async def fetch_latest_catalogs(config, cancel_event=None, *, services=None):
    """Discover each publication Arc from its own source, independent of reading."""
    import re
    from urllib.parse import urljoin, urlsplit
    from .scraper import WCTScraper, SyosetuScraper
    from bs4 import BeautifulSoup
    manager = services.get_toc_manager() if services is not None else TOCManager(get_platform_paths()[1])
    log = services.logger if services is not None else get_logger()
    options = dict(delay_between_requests=0.5, max_retries=2, cancel_event=cancel_event, log=log)
    results = {}
    for source in ('wct', 'syosetu'):
        try:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            if source == 'wct':
                async with WCTScraper(base_url=config.source.wct_base_url, **options) as scraper:
                    soup = BeautifulSoup(await scraper._fetch_html(scraper.base_url + '/'), 'html.parser')
                    arcs = set()
                    for link in soup.select('a[href]'):
                        url = urlsplit(urljoin(scraper.base_url + '/', link['href']))
                        match = re.match(r'^/(?:arc/)?arc-(\d+)(?:/|$)', url.path)
                        if match and url.hostname == urlsplit(scraper.base_url).hostname:
                            arcs.add(int(match.group(1)))
                    if not arcs:
                        raise ValueError('WCT yayın Arc bağlantısı bulunamadı.')
                    arc = 0
                    chapters = []
                    for candidate_arc in sorted(arcs, reverse=True):
                        candidate_chapters = await scraper.fetch_arc_toc_with_titles(candidate_arc)
                        if candidate_chapters:
                            arc = candidate_arc
                            chapters = candidate_chapters
                            break
            else:
                async with SyosetuScraper(**options) as scraper:
                    all_chapters = await scraper.get_chapter_list()
                    arc = max((ch.arc_number for ch in all_chapters), default=0)
                    # Also persist any intermediate newly-released Arcs (e.g. Arc 11 when both
                    # Arc 11 and Arc 12 appeared between checks) so TOC/Arc pickers never skip them.
                    known_arcs = set(manager.get_available_arcs(source='syosetu'))
                    prev_max_arc = max(known_arcs, default=0)
                    for new_arc in sorted({ch.arc_number for ch in all_chapters if prev_max_arc < ch.arc_number < arc}):
                        inter_chapters = [ch for ch in all_chapters if ch.arc_number == new_arc]
                        if inter_chapters:
                            await manager.merge_catalog(source, new_arc, inter_chapters, cancel_event=cancel_event)
                    chapters = [ch for ch in all_chapters if ch.arc_number == arc]
            if arc < 1 or not chapters:
                raise ValueError('Kaynağın son yayın fihristi boş.')
            results[source] = await manager.merge_catalog(source, arc, chapters, cancel_event=cancel_event)
        except TranslationCancelledError:
            raise
        except Exception as exc:
            log.debug('Yayın fihristi alınamadı (%s): %s', source, type(exc).__name__)
    return results
