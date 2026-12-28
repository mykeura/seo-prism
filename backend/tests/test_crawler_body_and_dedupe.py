# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Regressions for body reading, resource verification URLs and site dedupe.

Historic bugs: ``StreamReader.read(n)`` returned only one socket chunk and
truncated large HTML pages; deduping verification sets in normalized space
made the crawler request ``/blog`` instead of the linked ``/blog/``; and
http/https variants of one page were fetched twice because visited_urls
keeps the scheme while _is_same_domain ignores it.
"""
import asyncio
import http.server
import threading
import json

from click.testing import CliRunner
from cli import scan
from core.crawler import Crawler, _site_key


class _RouteHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self._respond(send_body=True)

    def do_HEAD(self):
        self._respond(send_body=False)

    def _respond(self, send_body):
        path = self.path.split('?', 1)[0]
        self.server.requests.append((self.command, path))
        route = self.server.routes.get(path)
        if route is None:
            body = '<html><head><title>Not found</title></head></html>'
            status, headers = 404, {'Content-Type': 'text/html; charset=utf-8'}
        else:
            status, headers, body = route
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if body is not None:
            self.send_header('Content-Length', str(len(body.encode())))
        self.end_headers()
        if send_body and body:
            self.wfile.write(body.encode())


class _Site:
    def __init__(self, routes):
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _RouteHandler)
        self.server.routes = routes
        self.server.requests = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()


async def _crawl(base, max_pages=10):
    async with Crawler(base, ignore_robots=True) as crawler:
        return await crawler.crawl(max_pages=max_pages)


def test_large_html_body_keeps_links_at_the_end():
    filler = 'x' * 300_000
    html = (
        '<!doctype html><html><head><title>Big</title></head><body>'
        '<h1>Big</h1>' + filler + '<a href="/deep">deep link</a></body></html>'
    )
    site = _Site({'/': (200, {'Content-Type': 'text/html; charset=utf-8'}, html)})
    try:
        results = asyncio.run(_crawl(site.base, max_pages=1))
        pages = [result for result in results if result.get('html')]
        assert len(pages) == 1
        assert '/deep' in pages[0]['html']
        assert any('deep' in link for link in pages[0]['links'])
    finally:
        site.close()


def test_resource_verification_requests_the_raw_url():
    site = _Site({
        '/': (200, {'Content-Type': 'text/html; charset=utf-8'},
              '<html><head><title>Home</title></head><body><img src="/blog/"></body></html>'),
        '/blog/': (200, {'Content-Type': 'image/png'}, ''),
        '/blog': (404, {'Content-Type': 'text/html; charset=utf-8'}, 'missing'),
    })
    try:
        asyncio.run(_crawl(site.base, max_pages=1))
        assert ('HEAD', '/blog/') in site.server.requests
        assert ('HEAD', '/blog') not in site.server.requests
    finally:
        site.close()


def test_site_key_ignores_scheme_and_www_but_not_host_or_path():
    assert _site_key('http://example.com/a') == _site_key('https://example.com/a')
    assert _site_key('http://www.example.com/a') == _site_key('https://example.com/a')
    assert _site_key('http://example.com:80/a') == _site_key('https://example.com:443/a')
    assert _site_key('http://example.com/a') != _site_key('http://example.com/b')
    assert _site_key('http://example.com/a') != _site_key('http://other.com/a')


def test_slash_sensitive_internal_links_are_requested_and_reported_separately():
    html_headers = {'Content-Type': 'text/html; charset=utf-8'}
    site = _Site({
        '/': (200, html_headers, '<html><body>'
              '<a href="/docs/">docs</a>'
              '<a href="/docs/#section">same docs</a>'
              '<a href="/docs">different URL</a></body></html>'),
        '/docs/': (200, html_headers, '<html><body><a href="guide">Guide</a></body></html>'),
        '/docs': (404, html_headers, '<html><body>Not found</body></html>'),
        '/docs/guide': (200, html_headers, '<html><body>Guide</body></html>'),
    })
    try:
        results = asyncio.run(_crawl(site.base))
        statuses = {result['url']: result['status'] for result in results}
        assert statuses[f'{site.base}/docs/'] == 200
        assert statuses[f'{site.base}/docs'] == 404
        assert statuses[f'{site.base}/docs/guide'] == 200
        assert site.server.requests.count(('GET', '/docs/')) == 1
        assert site.server.requests.count(('GET', '/docs')) == 1
        assert ('GET', '/guide') not in site.server.requests
        root = next(result for result in results if result['url'] == site.base)
        assert root['links'] == [f'{site.base}/docs/', f'{site.base}/docs']
    finally:
        site.close()


def test_site_key_preserves_non_root_trailing_slash():
    assert _site_key('https://example.com/a/') != _site_key('https://example.com/a')
    assert _site_key('https://example.com/a//') != _site_key('https://example.com/a/')
    assert _site_key('https://example.com/') == _site_key('https://example.com')


def test_cli_reports_only_the_missing_slash_variant_as_broken():
    html_headers = {'Content-Type': 'text/html; charset=utf-8'}
    site = _Site({
        '/': (200, html_headers, '<html><body>'
              '<a href="/docs/">working</a><a href="/docs">missing</a></body></html>'),
        '/docs/': (200, html_headers, '<html><body>Documentation</body></html>'),
        '/docs': (404, html_headers, '<html><body>Not found</body></html>'),
    })
    try:
        response = CliRunner().invoke(scan, ['--url', site.base, '--json'])
        assert response.exit_code == 0, response.output
        report = json.loads(response.stdout)
        assert report['scan']['total_pages'] == 2
        broken = [issue['url'] for issue in report['issues'] if issue['issue_type'] == 'broken_link']
        assert broken == [f'{site.base}/docs']
    finally:
        site.close()
