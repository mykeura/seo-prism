# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""
Tests for robots.txt compliance (backend/core/robots.py and its
integration in backend/core/crawler.py).

Every end-to-end test runs against a real local HTTP server (the conftest
pattern used by test_error_pages.py), so the robots.txt fetch, the gate and
the Crawl-delay pacing are exercised over actual requests.
"""
import asyncio
import functools
import http.server
import threading
import time

import aiohttp
import pytest

from core.crawler import Crawler, _USER_AGENT
from core.robots import RobotRules, RobotsCache, host_key

_PAGE = '<!doctype html><html><head><title>P</title></head><body><p>body</p></body></html>'


class _RecordingHandler(http.server.SimpleHTTPRequestHandler):
    """Static file server that records every request it receives."""

    def log_message(self, *args):
        pass

    def _record(self):
        self.server.requests.append(
            (self.command, self.path, time.monotonic(),
             self.headers.get('User-Agent', '')))

    def do_HEAD(self):
        self._record()
        super().do_HEAD()

    def do_GET(self):
        self._record()
        if (self.path.split('?')[0] == '/robots.txt'
                and self.server.robots_status is not None):
            self.send_response(self.server.robots_status)
            self.end_headers()
            return
        super().do_GET()


@pytest.fixture
def site(tmp_path):
    """Serve a small site: index linking a public page and a private one.

    Yields (base_url, server); tests write robots.txt into tmp_path and can
    force a robots.txt status via server.robots_status.
    """
    (tmp_path / 'index.html').write_text(
        '<!doctype html><html><head><title>Home</title></head><body>'
        '<a href="/public.html">public</a>'
        '<a href="/private/secret.html">secret</a></body></html>')
    (tmp_path / 'public.html').write_text(_PAGE)
    (tmp_path / 'private').mkdir()
    (tmp_path / 'private' / 'secret.html').write_text(_PAGE)

    handler = functools.partial(_RecordingHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    server.requests = []
    server.robots_status = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}', server
    finally:
        server.shutdown()
        server.server_close()


async def _crawl(base, **kwargs):
    async with Crawler(base, **kwargs) as crawler:
        results = await crawler.crawl(max_pages=10)
    return crawler, results


def _page_urls(results):
    return {r['url'] for r in results if not r.get('is_resource')}


def _requested_paths(server):
    return [path for _, path, _, _ in server.requests]


class TestRobotsGate:
    def test_disallowed_path_is_not_crawled(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /private/\n')

        crawler, results = asyncio.run(_crawl(base))

        assert _page_urls(results) == {base, f'{base}/public.html'}
        assert crawler.robots_skipped_count == 1
        assert crawler.robots_skipped_urls == {f'{base}/private/secret.html'}
        # No request of any kind (GET or HEAD) ever hit the disallowed path.
        assert all('/private/' not in path for path in _requested_paths(server))

    def test_robots_txt_is_fetched_with_the_real_user_agent(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /private/\n')

        asyncio.run(_crawl(base))

        robots_agents = [agent for _, path, _, agent in server.requests
                         if path == '/robots.txt']
        assert robots_agents == [_USER_AGENT]

    def test_missing_robots_txt_allows_everything(self, site, tmp_path):
        base, server = site
        # No robots.txt file: the server answers 404.

        crawler, results = asyncio.run(_crawl(base))

        assert f'{base}/private/secret.html' in _page_urls(results)
        assert crawler.robots_skipped_count == 0

    def test_server_error_robots_txt_disallows_everything(self, site, tmp_path):
        # RFC 9309 section 2.3.1.4: a 5xx robots.txt answer means complete
        # disallow, so nothing at all may be fetched.
        base, server = site
        server.robots_status = 500

        crawler, results = asyncio.run(_crawl(base))

        assert _page_urls(results) == set()
        # Only the queued base URL is recorded: the index was never
        # fetched, so its links were never discovered.
        assert crawler.robots_skipped_count == 1
        assert crawler.robots_server_error_status == 500

    def test_client_error_robots_txt_allows_everything(self, site, tmp_path):
        base, server = site
        server.robots_status = 404

        crawler, results = asyncio.run(_crawl(base))

        assert f'{base}/private/secret.html' in _page_urls(results)
        assert crawler.robots_skipped_count == 0
        assert crawler.robots_server_error_status is None

    def test_disallowed_base_url_crawls_nothing(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /\n')

        crawler, results = asyncio.run(_crawl(base))

        assert _page_urls(results) == set()
        assert crawler.robots_skipped_count == 1

    def test_skipped_page_is_not_head_verified_as_resource(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /private/\n')

        asyncio.run(_crawl(base))

        private_requests = [path for path in _requested_paths(server)
                            if '/private/' in path]
        assert private_requests == []
        assert '/robots.txt' in _requested_paths(server)


class TestIgnoreRobotsKeepsCurrentBehaviour:
    def test_disallowed_pages_are_crawled_and_robots_is_not_fetched(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /private/\n')

        crawler, results = asyncio.run(_crawl(base, ignore_robots=True))

        assert f'{base}/private/secret.html' in _page_urls(results)
        assert crawler.robots_skipped_count == 0
        assert '/robots.txt' not in _requested_paths(server)


class TestProductTokenGroup:
    def test_group_naming_the_bot_is_honored(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text(
            'User-agent: SEO-Prism\nDisallow: /private/\n')

        crawler, results = asyncio.run(_crawl(base))

        assert _page_urls(results) == {base, f'{base}/public.html'}
        assert crawler.robots_skipped_urls == {f'{base}/private/secret.html'}

    def test_named_group_beats_star_group(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text(
            'User-agent: SEO-Prism\nDisallow:\n\nUser-agent: *\nDisallow: /\n')

        crawler, results = asyncio.run(_crawl(base))

        assert f'{base}/private/secret.html' in _page_urls(results)
        assert crawler.robots_skipped_count == 0


class TestCrawlDelay:
    _INDEX = ('<!doctype html><html><head><title>Home</title></head><body>'
              '<a href="/p1.html">p1</a><a href="/p2.html">p2</a></body></html>')

    def _write_three_pages(self, tmp_path):
        (tmp_path / 'p1.html').write_text(_PAGE)
        (tmp_path / 'p2.html').write_text(_PAGE)
        (tmp_path / 'index.html').write_text(self._INDEX)

    def _page_times(self, server):
        return sorted(t for method, path, t, _ in server.requests
                      if method == 'GET' and path != '/robots.txt')

    def test_crawl_delay_paces_requests_to_the_host(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nCrawl-delay: 1\n')
        self._write_three_pages(tmp_path)

        asyncio.run(_crawl(base))

        times = self._page_times(server)
        assert len(times) == 3
        gaps = [b - a for a, b in zip(times, times[1:])]
        assert min(gaps) >= 0.9
        assert times[-1] - times[0] >= 1.8

    def test_no_crawl_delay_keeps_unpaced_behaviour(self, site, tmp_path):
        base, server = site
        self._write_three_pages(tmp_path)

        asyncio.run(_crawl(base))

        times = self._page_times(server)
        assert len(times) == 3
        assert times[-1] - times[0] < 2.0


class TestRulesAreCachedPerHost:
    def test_rules_fetched_once_per_host(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_text('User-agent: *\nDisallow: /private/\n')

        async def lookups():
            async with aiohttp.ClientSession() as session:
                cache = RobotsCache(session, 'cache-test/1.0')
                first = await cache.rules_for(base)
                second = await cache.rules_for(base)
                assert first is second

        asyncio.run(lookups())

        assert _requested_paths(server).count('/robots.txt') == 1


def _rules(text, base='http://site.test/'):
    return RobotRules.from_text(text, 'SEO-Prism', host_key(base))


class TestRfc9309Matching:
    """The in-house matcher: wildcards, '$', longest match, Allow ties.

    urllib.robotparser was first-match and understood no wildcards, so a
    Shopify robots.txt of 'Allow: /' plus long faceted-search Disallows
    let every disallowed URL through.
    """

    def test_shopify_allow_all_then_faceted_disallow(self):
        rules = _rules(
            'User-agent: *\n'
            'Allow: /\n'
            'Disallow: /collections/*sort_by*\n'
            'Disallow: /collections/*filter*&*filter*\n')

        assert not rules.can_fetch(
            'http://site.test/collections/sale?sort_by=price-descending')
        assert not rules.can_fetch(
            'http://site.test/collections/sale'
            '?filter.v.price.lte=150&filter.p.m.color=red')
        # Plain collection pages stay allowed via 'Allow: /'.
        assert rules.can_fetch('http://site.test/collections/sale')

    def test_dollar_anchor_only_matches_exact_path(self):
        rules = _rules('User-agent: *\nDisallow: /page$\n')

        assert not rules.can_fetch('http://site.test/page')
        assert rules.can_fetch('http://site.test/pages')
        assert rules.can_fetch('http://site.test/page?x=1')

    def test_tie_break_allow_wins(self):
        rules = _rules('User-agent: *\nDisallow: /ab\nAllow: /ab\n')

        assert rules.can_fetch('http://site.test/ab')

    def test_longest_match_wins(self):
        rules = _rules('User-agent: *\nDisallow: /\nAllow: /collections/\n')

        assert rules.can_fetch('http://site.test/collections/x')
        assert not rules.can_fetch('http://site.test/other')

    def test_star_matches_any_sequence(self):
        rules = _rules('User-agent: *\nDisallow: /*.pdf$\n')

        assert not rules.can_fetch('http://site.test/a/b/file.pdf')
        assert rules.can_fetch('http://site.test/a/b/file.pdfx')

    def test_percent_encoding_is_normalized_on_both_sides(self):
        rules = _rules('User-agent: *\nDisallow: /caf%C3%A9\n')

        assert not rules.can_fetch('http://site.test/caf%C3%A9')
        assert not rules.can_fetch('http://site.test/caf%c3%a9')
        assert rules.can_fetch('http://site.test/cafes')

    def test_robots_txt_itself_is_always_allowed(self):
        rules = _rules('User-agent: *\nDisallow: /\n')

        assert rules.can_fetch('http://site.test/robots.txt')

    def test_multiple_groups_for_same_agent_merge(self):
        rules = _rules(
            'User-agent: *\nDisallow: /a\n\n'
            'User-agent: *\nDisallow: /b\n')

        assert not rules.can_fetch('http://site.test/a')
        assert not rules.can_fetch('http://site.test/b')

    def test_consecutive_user_agents_share_one_group(self):
        rules = _rules(
            'User-agent: SEO-Prism\n'
            'User-agent: OtherBot\n'
            'Disallow: /private\n')

        assert not rules.can_fetch('http://site.test/private/x')

    def test_prefix_tokens_do_not_govern(self):
        # RFC 9309 compares product tokens for equality: 'S', 'SEO' or
        # 'prism' are not 'SEO-Prism' groups and must not govern.
        rules = _rules(
            'User-agent: S\nDisallow: /\n\n'
            'User-agent: SEO\nDisallow: /\n\n'
            'User-agent: prism\nDisallow: /\n\n'
            'User-agent: *\nAllow: /\n')

        assert rules.can_fetch('http://site.test/anything')

    def test_empty_user_agent_line_never_matches(self):
        rules = _rules(
            'User-agent:\nDisallow: /\n\n'
            'User-agent: *\nAllow: /\n')

        assert rules.can_fetch('http://site.test/anything')

    def test_versioned_product_token_still_matches(self):
        # 'SEO-Prism/2.0' shares our product token before the '/'.
        rules = _rules(
            'User-agent: seo-prism/2.0\nDisallow: /private\n\n'
            'User-agent: *\nAllow: /\n')

        assert not rules.can_fetch('http://site.test/private/x')
        assert rules.can_fetch('http://site.test/other')

    def test_no_product_token_uses_only_star_group(self):
        # A browser UA has no robots token: '*'-only selection.
        rules = RobotRules.from_text(
            'User-agent: SEO-Prism\nDisallow: /\n\n'
            'User-agent: *\nDisallow: /private\n',
            None, host_key('http://site.test/'))

        assert not rules.can_fetch('http://site.test/private/x')
        assert rules.can_fetch('http://site.test/other')


class TestDelayFor:
    def test_crawl_delay(self):
        rules = _rules('User-agent: *\nCrawl-delay: 2\n')
        assert rules.delay_for('http://site.test/page') == 2.0

    def test_request_rate(self):
        rules = _rules('User-agent: *\nRequest-rate: 1/3\n')
        assert rules.delay_for('http://site.test/page') == 3.0

    def test_request_rate_fractional_interval(self):
        rules = _rules('User-agent: *\nRequest-rate: 5/2\n')
        assert rules.delay_for('http://site.test/page') == 0.4

    def test_most_restrictive_wins(self):
        rules = _rules('User-agent: *\nCrawl-delay: 5\nRequest-rate: 1/1\n')
        assert rules.delay_for('http://site.test/page') == 5.0

    def test_no_directives_means_no_pace(self):
        rules = _rules('User-agent: *\nDisallow:\n')
        assert rules.delay_for('http://site.test/page') is None

    def test_other_host_is_not_paced(self):
        rules = _rules('User-agent: *\nCrawl-delay: 2\n')
        assert rules.delay_for('https://other.test/page') is None

    def test_product_token_delay_governs(self):
        rules = _rules(
            'User-agent: *\nCrawl-delay: 1\n\nUser-agent: SEO-Prism\nCrawl-delay: 3\n')
        assert rules.delay_for('http://site.test/page') == 3.0

    def test_allow_all_rules_never_pace(self):
        rules = RobotRules(None, 'SEO-Prism', host_key('http://site.test/'))
        assert rules.delay_for('http://site.test/page') is None
        assert rules.can_fetch('http://site.test/page') is True


class TestRobotsEncoding:
    """A non-UTF-8 byte must never turn the rules into allow-all."""

    def test_latin1_body_still_disallows(self, site, tmp_path):
        base, server = site
        (tmp_path / 'robots.txt').write_bytes(
            b'# Caf\xe9\nUser-agent: *\nDisallow: /private\n')

        crawler, results = asyncio.run(_crawl(base))

        assert f'{base}/private/secret.html' not in _page_urls(results)
        assert crawler.robots_skipped_urls == {f'{base}/private/secret.html'}

    def test_undecodable_body_with_utf8_charset_still_disallows(self):
        # aiohttp used to raise UnicodeDecodeError from response.text() and
        # the except turned the whole file into allow-all.
        import http.server

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/robots.txt':
                    body = b'# Caf\xe9\nUser-agent: *\nDisallow: /private\n'
                    self.send_response(200)
                    self.send_header('Content-Type',
                                     'text/plain; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_address[1]}'
        try:
            async def _load():
                async with aiohttp.ClientSession() as session:
                    return await RobotRules.load(
                        session, f'{base}/robots.txt', _USER_AGENT,
                        'SEO-Prism', host_key(base))
            rules = asyncio.run(_load())
        finally:
            server.shutdown()
            server.server_close()

        assert not rules.can_fetch(f'{base}/private/x')
        assert rules.server_error_status is None

    def test_503_rules_disallow_all_and_expose_status(self):
        import http.server

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(503)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_address[1]}'
        try:
            async def _load():
                async with aiohttp.ClientSession() as session:
                    return await RobotRules.load(
                        session, f'{base}/robots.txt', _USER_AGENT,
                        'SEO-Prism', host_key(base))
            rules = asyncio.run(_load())
        finally:
            server.shutdown()
            server.server_close()

        assert not rules.can_fetch(f'{base}/anything')
        assert rules.server_error_status == 503


class TestServerErrorBlocksTheScan:
    def test_pipeline_reports_503_robots_as_blocked(self, site, tmp_path):
        from core.pipeline import ScanBlockedByRobots, run_scan_pipeline
        from database import Database

        base, server = site
        server.robots_status = 503
        db = Database(':memory:')
        try:
            with pytest.raises(ScanBlockedByRobots, match='HTTP 503'):
                asyncio.run(
                    run_scan_pipeline(db, base, max_pages=10,
                                      ignore_robots=False))
        finally:
            db.close()
