# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""X-Robots-Tag parsing in is_indexable: multi-value headers and bot scoping.

A server may send several X-Robots-Tag headers (or one per bot); only the
directives aimed at this crawler ('*', googlebot or its own product token)
govern indexability, and parameterized directives like max-snippet:-1 must
not be mistaken for a bot name.
"""

import asyncio
import http.server
import threading

import pytest

from core.crawler import Crawler
from core.indexability import is_indexable


def _page(x_robots, status=200):
    return {
        'url': 'https://example.com/',
        'status': status,
        'html': '<html><head><title>T</title></head></html>',
        'headers': {'x-robots-tag': x_robots} if x_robots is not None else {},
    }


class TestXRobotsTagDirectives:
    def test_global_noindex(self):
        assert is_indexable(_page('noindex')) is False

    def test_global_none(self):
        assert is_indexable(_page('none')) is False

    def test_googlebot_scoped_noindex(self):
        assert is_indexable(_page('googlebot: noindex')) is False

    def test_unrelated_bot_scope_ignored(self):
        assert is_indexable(_page('bingbot: noindex')) is True

    def test_newline_separated_unrelated_bot_then_global(self):
        assert is_indexable(_page('bingbot: noindex\nindex')) is True
        assert is_indexable(_page('bingbot: index\nnoindex')) is False

    def test_parameterized_directives_are_not_bot_names(self):
        assert is_indexable(_page('max-snippet:-1, noindex')) is False
        assert is_indexable(
            _page('unavailable_after: 25 Jun 2026 15:00:00 PST')) is True

    def test_list_values_are_merged(self):
        assert is_indexable(_page(['follow', 'noindex'])) is False

    def test_custom_product_token(self):
        assert is_indexable(
            _page('mybot: noindex'), product_token='MyBot') is False
        assert is_indexable(_page('mybot: noindex')) is True


class _TwoXRobotsHandler(http.server.BaseHTTPRequestHandler):
    """Sends two separate X-Robots-Tag header lines."""

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('X-Robots-Tag', 'follow')
        self.send_header('X-Robots-Tag', 'noindex')
        self.end_headers()
        self.wfile.write(b'<html><head><title>T</title></head></html>')

    def log_message(self, *args):
        pass


@pytest.fixture
def two_header_site():
    server = http.server.ThreadingHTTPServer(
        ('127.0.0.1', 0), _TwoXRobotsHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_multiple_x_robots_tag_headers_are_all_honoured(two_header_site):
    async def run():
        async with Crawler(two_header_site, ignore_robots=True) as crawler:
            return await crawler._fetch_page(two_header_site)

    page = asyncio.run(run())

    assert page['status'] == 200
    assert is_indexable(page) is False
