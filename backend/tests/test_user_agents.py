# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""User-agent profile resolution and end-to-end UA selection tests."""

import asyncio
import http.server
import threading

import pytest

from core.crawler import Crawler, _USER_AGENT
from core.user_agents import resolve_user_agent


class TestResolveUserAgent:
    def test_none_defaults_to_seo_prism(self):
        resolved = resolve_user_agent(None)
        assert resolved.header == _USER_AGENT
        assert resolved.product_token == 'SEO-Prism'

    def test_explicit_seo_prism_profile(self):
        resolved = resolve_user_agent('seo-prism')
        assert resolved.header == _USER_AGENT
        assert resolved.product_token == 'SEO-Prism'

    def test_googlebot_profile(self):
        resolved = resolve_user_agent('googlebot')
        assert 'Googlebot/2.1' in resolved.header
        assert resolved.product_token == 'Googlebot'

    def test_chrome_profile_has_no_robots_token(self):
        resolved = resolve_user_agent('chrome')
        assert 'Chrome/' in resolved.header
        assert 'compatible' not in resolved.header
        # A real browser UA has no robots product token: only the '*'
        # group governs.
        assert resolved.product_token is None

    def test_custom_string_used_verbatim(self):
        resolved = resolve_user_agent('MyAuditBot/1.0 (+https://me.test)')
        assert resolved.header == 'MyAuditBot/1.0 (+https://me.test)'
        assert resolved.product_token is None

    @pytest.mark.parametrize('value', ['', '   ', 'a\nb', 'a\rb',
                                       'a\x7fb', 'Bot/1.0 café',
                                       'x' * 513])
    def test_invalid_values_raise(self, value):
        with pytest.raises(ValueError):
            resolve_user_agent(value)

    def test_boundary_length_is_accepted(self):
        assert resolve_user_agent('x' * 512).header == 'x' * 512


class _HeaderRecorder(http.server.BaseHTTPRequestHandler):
    """Static server that records the User-Agent of every request."""

    def do_GET(self):
        self.server.user_agents.append(self.headers.get('User-Agent'))
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(b'<html><head><title>T</title></head></html>')

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    server = http.server.ThreadingHTTPServer(
        ('127.0.0.1', 0), _HeaderRecorder)
    server.user_agents = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}', server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class TestCrawlerSendsChosenUserAgent:
    @pytest.mark.parametrize('profile', ['seo-prism', 'googlebot', 'chrome'])
    def test_profile_header_is_sent(self, site, profile):
        base, server = site
        resolved = resolve_user_agent(profile)

        async def run():
            async with Crawler(base, ignore_robots=True,
                               user_agent=resolved) as crawler:
                await crawler._fetch_page(base)

        asyncio.run(run())

        assert server.user_agents == [resolved.header]

    def test_default_identity_unchanged(self, site):
        base, server = site

        async def run():
            async with Crawler(base, ignore_robots=True) as crawler:
                await crawler._fetch_page(base)

        asyncio.run(run())

        assert server.user_agents == [_USER_AGENT]
