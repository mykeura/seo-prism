# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""
Regression test: external non-anchor resources must be verified.

Historic bug: crawl() only queued external *anchors* for verification.
Images, scripts and stylesheets hosted on another domain (a CDN, a font
host...) were skipped, so they never reached url_status_map and
BrokenLinksModule reported nothing. The crawl runs against a mocked
aiohttp session, so these tests use no network.
"""
import asyncio

import pytest

from core.crawler import Crawler
from modules.broken_links import BrokenLinksModule

_BASE = 'http://site.test/'

_PAGE = '''<!doctype html>
<html><head><title>Home</title>
<link rel="stylesheet" href="https://cdn.other.test/broken.css">
<script src="https://cdn.other.test/broken.js"></script>
</head><body>
<img src="https://cdn.other.test/broken.png">
<img src="/local.png">
<a href="https://ext.other.test/page">external</a>
</body></html>'''


class _FakeContent:
    """Mirrors aiohttp's response.content: read(n) yields body bytes."""

    def __init__(self, body: str):
        self._body = body.encode()

    async def read(self, n=-1):
        if n is None or n < 0:
            n = len(self._body)
        chunk, self._body = self._body[:n], self._body[n:]
        return chunk


class _FakeResponse:
    def __init__(self, status, body=''):
        self.status = status
        self._body = body
        self.headers = {'Content-Type': 'text/html'}
        self.charset = 'utf-8'
        self.content = _FakeContent(body)

    async def text(self):
        return self._body


class _FakeResponseContext:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        return self._response

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSession:
    """Serves the fixture page over GET; every HEAD answers 404."""

    def __init__(self):
        self.head_requests = []

    def get(self, url, **kwargs):
        return _FakeResponseContext(_FakeResponse(200, _PAGE))

    def head(self, url, **kwargs):
        self.head_requests.append(url)
        return _FakeResponseContext(_FakeResponse(404))

    async def close(self):
        pass


def _crawl_results():
    crawler = Crawler(_BASE)
    crawler.session = _FakeSession()
    results = asyncio.run(crawler.crawl(max_pages=10))
    return crawler, results


def _resource_statuses(results):
    return {r['url']: r['status'] for r in results if r.get('is_resource')}


class TestExternalResourceVerification:
    def test_external_non_anchor_resources_are_head_checked(self):
        crawler, results = _crawl_results()
        statuses = _resource_statuses(results)

        # Before the fix these three were never requested and thus absent.
        assert statuses['https://cdn.other.test/broken.css'] == 404
        assert statuses['https://cdn.other.test/broken.js'] == 404
        assert statuses['https://cdn.other.test/broken.png'] == 404

        # Preserved behaviour: same-domain resources and external anchors
        # keep being verified, each exactly once.
        assert statuses['http://site.test/local.png'] == 404
        assert statuses['https://ext.other.test/page'] == 404
        assert len(crawler.session.head_requests) == 5
        assert len(set(crawler.session.head_requests)) == 5

    def test_broken_external_resources_are_reported(self, temp_db):
        _, results = _crawl_results()

        scan_id = temp_db.create_scan(_BASE)
        issues = BrokenLinksModule(temp_db).analyze(scan_id, results)
        issue_types = {i['url']: i['issue_type'] for i in issues}

        assert issue_types['https://cdn.other.test/broken.png'] == 'broken_image'
        assert issue_types['https://cdn.other.test/broken.js'] == 'broken_script'
        assert issue_types['https://cdn.other.test/broken.css'] == 'broken_stylesheet'


class _HeadStatusSession:
    """HEAD answers one fixed status, GET another; records every call."""

    def __init__(self, head_status, get_status=200):
        self.head_status = head_status
        self.get_status = get_status
        self.head_calls = []
        self.get_calls = []

    def head(self, url, **kwargs):
        self.head_calls.append(url)
        return _FakeResponseContext(_FakeResponse(self.head_status))

    def get(self, url, **kwargs):
        self.get_calls.append(url)
        return _FakeResponseContext(_FakeResponse(self.get_status))

    async def close(self):
        pass


def _fetch_resource_with(session, url):
    crawler = Crawler(_BASE)
    crawler.session = session
    return asyncio.run(crawler._fetch_resource(url))


class TestHeadUnsupportedFallback:
    """HEAD 405/501 means HEAD is unsupported; the GET status must win."""

    _URL = 'https://cdn.other.test/asset.png'

    @pytest.mark.parametrize('head_status,get_status,expected', [
        (405, 200, 200),  # HEAD unsupported, GET proves the resource is healthy
        (501, 200, 200),  # same for Not Implemented
        (405, 404, 404),  # the reported status comes from GET, not HEAD
    ])
    def test_unsupported_head_retries_with_get(self, head_status, get_status, expected):
        session = _HeadStatusSession(head_status=head_status, get_status=get_status)

        result = _fetch_resource_with(session, self._URL)

        assert result['status'] == expected
        assert session.head_calls == [self._URL]
        assert session.get_calls == [self._URL]

    def test_other_head_status_is_reported_without_retry(self):
        session = _HeadStatusSession(head_status=404)

        result = _fetch_resource_with(session, self._URL)

        assert result['status'] == 404
        assert session.get_calls == []


class TestLinkRelResources:
    """<link> rels that name an origin, not a resource, are not verified."""

    def _extract(self, html):
        from bs4 import BeautifulSoup
        crawler = Crawler(_BASE)
        soup = BeautifulSoup(html, 'html.parser')
        _, resources = crawler._extract_links(soup, _BASE)
        return resources

    def test_origin_rels_are_not_recorded_as_resources(self):
        html = '''<html><head>
<link rel="preconnect" href="https://cdn.other.test">
<link rel="dns-prefetch" href="//cdn.other.test">
<link rel="preconnect stylesheet" href="/mixed.css">
</head><body></body></html>'''
        resources = self._extract(html)
        urls = [r['url'] for r in resources]

        assert 'https://cdn.other.test' not in urls
        assert 'http://site.test/mixed.css' in urls

    def test_link_rel_is_lowercased_for_the_resource_type(self):
        html = ('<html><head>'
                '<link rel="Stylesheet" href="/main.css">'
                '</head><body></body></html>')
        resources = self._extract(html)

        stylesheet = [r for r in resources if r['url'].endswith('/main.css')]
        assert len(stylesheet) == 1
        assert stylesheet[0]['type'] == 'stylesheet'


class TestLinkRelEndToEnd:
    """A preconnect origin must not become a broken_resource report."""

    def _serve(self, handler):
        import functools
        import http.server
        import threading
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server

    def test_preconnect_and_mixed_case_stylesheet(self, temp_db):
        import http.server
        from core.pipeline import run_scan_pipeline

        class _OriginHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(404)
                self.end_headers()

            def do_HEAD(self):
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        origin = self._serve(_OriginHandler)
        origin_port = origin.server_address[1]

        page = (f'<html><head><title>T</title>'
                f'<link rel="preconnect" href="http://127.0.0.1:{origin_port}">'
                f'<link rel="Stylesheet" href="/missing.css">'
                f'</head><body>body</body></html>').encode()

        class _SiteHandler(_OriginHandler):
            def do_GET(self):
                if self.path == '/':
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html')
                    self.send_header('Content-Length', str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
                else:
                    super().do_GET()

        site = self._serve(_SiteHandler)
        base = f'http://127.0.0.1:{site.server_address[1]}/'
        try:
            result = asyncio.run(
                run_scan_pipeline(temp_db, base, max_pages=5,
                                  ignore_robots=True))
        finally:
            site.shutdown()
            site.server_close()
            origin.shutdown()
            origin.server_close()

        types = [i['issue_type'] for i in result['issues']]
        assert types.count('broken_stylesheet') == 1
        assert 'broken_resource' not in types
