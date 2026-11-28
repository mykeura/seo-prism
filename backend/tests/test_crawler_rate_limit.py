# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""HTTP 429/503 retry, cooldown and adaptive pacing tests.

A 429 answered by a real origin (Shopify rate-limits burst requests) used
to be stored as the resource's final status, so broken_links reported
hundreds of false "Broken link (HTTP 429)". The crawler now retries the
request, paces the whole host while it waits and flags a still-limited
response as rate_limited instead of broken.
"""

import asyncio
import http.server
import threading
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import aiohttp
import pytest

import core.crawler as crawler_module
from core.crawler import Crawler, _USER_AGENT, _MAX_RATE_LIMIT_RETRIES
from core.robots import host_key


class _FlakyHandler(http.server.BaseHTTPRequestHandler):
    """Answers each (method, path) with the next status in server.plan.

    server.plan[(method, path)] is a list of (status, extra_headers)
    steps; once exhausted the last step repeats. Every hit is recorded in
    server.hits so tests can count retries.
    """

    def _serve(self, method):
        steps = self.server.plan.get((method, self.path)) \
            or self.server.plan.get(('*', self.path))
        self.server.hits.append((method, self.path))
        if steps is None:
            self.send_response(404)
            self.end_headers()
            return
        status, extra = steps[min(
            self.server.counts.get((method, self.path), 0),
            len(steps) - 1)]
        self.server.counts[(method, self.path)] = \
            self.server.counts.get((method, self.path), 0) + 1
        self.send_response(status)
        for name, value in extra.items():
            self.send_header(name, value)
        if status == 200:
            self.send_header('Content-Type', 'text/html')
        self.end_headers()
        if method == 'GET' and status == 200:
            self.wfile.write(b'<html><head><title>T</title></head></html>')

    def do_GET(self):
        self._serve('GET')

    def do_HEAD(self):
        self._serve('HEAD')

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    """A threaded local HTTP server driven by `server.plan` step lists."""
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _FlakyHandler)
    server.plan = {}
    server.hits = []
    server.counts = {}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}', server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def recorded_sleeps(monkeypatch):
    """Instant asyncio.sleep that records every requested delay.

    The wait values stay real (Retry-After, backoff, cooldown), so pacing
    arithmetic can be asserted without the test actually sleeping. The
    yield to the loop is kept: aiohttp still gets scheduled fairly.
    """
    delays = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay, *args, **kwargs):
        delays.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, 'sleep', fake_sleep)
    return delays


def _hits_for(server, method, path):
    return [h for h in server.hits if h == (method, path)]


async def _fetch_one_page(base):
    async with Crawler(base, ignore_robots=True) as crawler:
        return await crawler._fetch_page(base)


async def _fetch_one_resource(base):
    async with Crawler(base, ignore_robots=True) as crawler:
        return await crawler._fetch_resource(base)


class TestRateLimitRetries:
    def test_429_then_200_returns_ok(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(429, {}), (429, {}), (200, {})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 200
        assert 'rate_limited' not in result
        # Initial request plus two retries.
        assert len(_hits_for(server, 'GET', '/')) == 3
        # Two waits were requested before the successful attempt.
        assert len(recorded_sleeps) == 2

    def test_429_honours_retry_after_seconds(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(429, {'Retry-After': '2'}), (200, {})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 200
        assert recorded_sleeps[0] == 2

    def test_429_honours_retry_after_http_date(self, site, recorded_sleeps):
        base, server = site
        retry_at = format_datetime(
            datetime.now(timezone.utc) + timedelta(seconds=5))
        server.plan[('GET', '/')] = [
            (429, {'Retry-After': retry_at}), (200, {})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 200
        # The recorded wait is clamped into [1, 60]; the HTTP-date lands
        # just under the requested 5 seconds of parsing overhead.
        assert 1 <= recorded_sleeps[0] <= 5

    def test_429_without_retry_after_uses_backoff(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [
            (429, {}), (429, {}), (429, {}), (200, {})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 200
        # Exponential backoff 1, 2, 4 (+jitter < 0.5 each).
        assert 1 <= recorded_sleeps[0] < 1.5
        assert 2 <= recorded_sleeps[1] < 2.5
        assert 4 <= recorded_sleeps[2] < 4.5

    def test_503_is_retried_too(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(503, {}), (200, {})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 200
        assert 'rate_limited' not in result
        assert len(_hits_for(server, 'GET', '/')) == 2

    def test_exhausted_retries_flag_rate_limited(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(429, {'Retry-After': '1'})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 429
        assert result['rate_limited'] is True
        assert len(_hits_for(server, 'GET', '/')) == _MAX_RATE_LIMIT_RETRIES + 1

    def test_exhausted_503_flags_rate_limited(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(503, {'Retry-After': '1'})]

        result = asyncio.run(_fetch_one_page(base))

        assert result['status'] == 503
        assert result['rate_limited'] is True

    def test_resource_head_is_retried(self, site, recorded_sleeps):
        base, server = site
        server.plan[('HEAD', '/img.png')] = [(429, {'Retry-After': '1'}),
                                             (200, {})]

        result = asyncio.run(_fetch_one_resource(f'{base}/img.png'))

        assert result['status'] == 200
        assert 'rate_limited' not in result
        assert len(_hits_for(server, 'HEAD', '/img.png')) == 2

    def test_resource_get_fallback_is_retried(self, site, recorded_sleeps):
        base, server = site
        # HEAD not implemented (405): the GET fallback must retry 429s too.
        server.plan[('HEAD', '/img.png')] = [(405, {})]
        server.plan[('GET', '/img.png')] = [(429, {'Retry-After': '1'}),
                                           (200, {})]

        result = asyncio.run(_fetch_one_resource(f'{base}/img.png'))

        assert result['status'] == 200
        assert 'rate_limited' not in result
        assert len(_hits_for(server, 'GET', '/img.png')) == 2


class TestCooldownAndPacing:
    def test_429_earns_host_a_minimum_interval(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(429, {'Retry-After': '1'}), (200, {})]

        async def run():
            async with Crawler(base, ignore_robots=True) as crawler:
                await crawler._fetch_page(base)
                return crawler

        # The crawl finished inside run(); assert on the recorded state.
        crawler = asyncio.run(run())
        key = host_key(base)
        # First 429: the adaptive interval starts at 0.25 s.
        assert crawler._host_min_interval[key] == \
            pytest.approx(crawler_module._ADAPTIVE_PACE_START_SECONDS)

    def test_second_429_doubles_the_interval(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [
            (429, {'Retry-After': '1'}), (429, {'Retry-After': '1'}),
            (200, {})]

        async def run():
            async with Crawler(base, ignore_robots=True) as crawler:
                await crawler._fetch_page(base)
                return crawler

        crawler = asyncio.run(run())
        key = host_key(base)
        assert crawler._host_min_interval[key] == pytest.approx(0.5)

    def test_other_requests_wait_out_the_cooldown(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/')] = [(429, {'Retry-After': '30'}), (200, {})]
        server.plan[('GET', '/other')] = [(200, {})]

        async def run():
            async with Crawler(base, ignore_robots=True) as crawler:
                recorded_sleeps.clear()
                first = asyncio.create_task(crawler._fetch_page(base))
                # Wait until the first request hit its 429 and raised the
                # cooldown; the fake sleep does not actually wait, so poll
                # the shared host state instead of a timer.
                for _ in range(1000):
                    if crawler._host_cooldown_until:
                        break
                    await asyncio.sleep(0)
                second = await crawler._fetch_page(f'{base}/other')
                await first
                return second

        result = asyncio.run(run())

        assert result['status'] == 200
        # Some request (the second fetch's pace, the first fetch's retry)
        # had to wait out most of the 30 s cooldown; the fake sleep
        # records the delay without actually waiting.
        assert any(delay > 20 for delay in recorded_sleeps)

    def test_healthy_host_is_unpaced(self, site, recorded_sleeps):
        base, server = site
        server.plan[('GET', '/a')] = [(200, {})]
        server.plan[('GET', '/b')] = [(200, {})]

        async def run():
            async with Crawler(base, ignore_robots=True) as crawler:
                await crawler._fetch_page(f'{base}/a')
                await crawler._fetch_page(f'{base}/b')

        asyncio.run(run())

        assert recorded_sleeps == []

    def test_external_host_gets_cooldown_pacing(self, site, recorded_sleeps):
        base, server = site
        server.plan[('HEAD', '/img.png')] = [(429, {'Retry-After': '30'}),
                                             (200, {})]
        server.plan[('HEAD', '/img2.png')] = [(200, {})]

        async def run():
            # base_url on a different host makes the fetched URLs external;
            # rate-limit pacing must apply to them too.
            async with Crawler('http://example.test/',
                               ignore_robots=True) as crawler:
                first = asyncio.create_task(
                    crawler._fetch_resource(f'{base}/img.png'))
                for _ in range(1000):
                    if crawler._host_cooldown_until:
                        break
                    await asyncio.sleep(0)
                second = await crawler._fetch_resource(f'{base}/img2.png')
                await first
                return second

        result = asyncio.run(run())

        assert result['status'] == 200
        assert any(delay > 20 for delay in recorded_sleeps)


class _CannedResponse:
    """Minimal aiohttp-response stand-in for _request() unit tests."""

    def __init__(self, status, headers=None):
        self.status = status
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _LinksThen429Handler(http.server.BaseHTTPRequestHandler):
    """Root serves a link list; every linked URL answers 429."""

    def do_GET(self):
        self.server.hits.append(('GET', self.path))
        if self.path == '/':
            anchors = ''.join(
                f'<a href="/p{i}">x</a>' for i in range(30))
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(
                f'<html><body>{anchors}</body></html>'.encode())
        else:
            self.send_response(429)
            self.send_header('Retry-After', '1')
            self.end_headers()

    def log_message(self, *args):
        pass


class TestRateLimitCircuitBreaker:
    """A host that only ever answers 429 must not stall the scan."""

    def test_five_consecutive_exhausted_trip_the_host(
            self, recorded_sleeps):
        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), _LinksThen429Handler)
        server.hits = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_address[1]}'
        try:
            async def run():
                async with Crawler(base, ignore_robots=True) as crawler:
                    return await crawler.crawl(), crawler

            pages, crawler = asyncio.run(run())
        finally:
            server.shutdown()
            server.server_close()

        key = host_key(base)
        assert key in crawler.rate_limit_tripped_hosts
        # The page crawl dequeues links in batches of 20: batch one earns
        # the trip (5 consecutive exhausted fetches), batch two never
        # reaches the wire — whichever 10 links were still queued stay
        # unvisited and produce no requests at all.
        unvisited = crawler.unvisited_due_to_rate_limit
        assert len(unvisited) == 10
        unvisited_paths = {u.rsplit('/', 1)[-1] for u in unvisited}
        hit_paths = {path for _, path in server.hits}
        assert not (unvisited_paths & {
            p.rsplit('/', 1)[-1] for p in hit_paths})
        urls = {p['url'] for p in pages}
        assert not (set(unvisited) & urls)

    def test_success_resets_the_consecutive_count(
            self, recorded_sleeps):
        crawler = Crawler('http://site.test/', ignore_robots=True)
        key = host_key('http://site.test/')

        async def run():
            for _ in range(4):
                async with crawler._request(
                        lambda: _CannedResponse(429, {'Retry-After': '1'}),
                        'http://site.test/') as (_resp, limited):
                    assert limited is True
            assert crawler._host_consecutive_limited[key] == 4

            # Any real response clears the strike count.
            async with crawler._request(
                    lambda: _CannedResponse(200),
                    'http://site.test/') as (resp, limited):
                assert resp.status == 200 and limited is False
            assert crawler._host_consecutive_limited[key] == 0

            for _ in range(2):
                async with crawler._request(
                        lambda: _CannedResponse(429, {'Retry-After': '1'}),
                        'http://site.test/') as (_resp, _limited):
                    pass
            assert crawler._host_consecutive_limited[key] == 2

        asyncio.run(run())
        assert key not in crawler.rate_limit_tripped_hosts

    def test_cumulative_sleep_budget_trips_early(
            self, recorded_sleeps):
        # 4 sleeps x 60 s per request: 240 s after the first exhausted
        # request, over the 300 s budget after the second — the host trips
        # before the 5-strike count is reached.
        crawler = Crawler('http://site.test/', ignore_robots=True)
        key = host_key('http://site.test/')

        async def run():
            for _ in range(2):
                async with crawler._request(
                        lambda: _CannedResponse(
                            429, {'Retry-After': '60'}),
                        'http://site.test/') as (_resp, limited):
                    assert limited is True

        asyncio.run(run())

        assert crawler._host_rate_limit_sleep[key] == 480.0
        assert key in crawler.rate_limit_tripped_hosts

    def test_queued_urls_of_tripped_host_go_unvisited(
            self, recorded_sleeps):
        crawler = Crawler('http://site.test/', ignore_robots=True)
        crawler.rate_limit_tripped_hosts.add(host_key('http://site.test/'))

        async def run():
            # No session needed: the trip check fires before any request.
            crawler.session = object()
            result = await crawler._fetch_page('http://site.test/page')
            return result

        result = asyncio.run(run())

        assert result is None
        assert 'http://site.test/page' in \
            crawler.unvisited_due_to_rate_limit


class TestRateLimitedRoot:
    def test_root_rate_limited_is_a_clear_target_error(self):
        from core.pipeline import (ScanTargetUnreachable,
                                   ensure_target_was_crawled)

        pages = [{
            'url': 'http://site.test',
            'status': 429,
            'rate_limited': True,
            'html': None,
            'links': [],
            'resources': [],
        }]

        with pytest.raises(ScanTargetUnreachable, match='rate-limiting'):
            ensure_target_was_crawled(pages, 'http://site.test/', set())


class TestMidRetryTrip:
    def test_tripped_mid_retry_yields_rate_limited_not_closed_response(
            self, site, monkeypatch):
        """A host tripped by another in-flight request while this one slept
        must end the retry loop with (None, True): yielding the already
        closed response surfaced as status 0 'Connection closed'."""
        base, server = site
        server.plan[('GET', '/page')] = [
            (429, {'Retry-After': '1', 'Content-Type': 'text/html'})]

        real_sleep = asyncio.sleep
        sleeps = []

        async def fake_sleep(delay, *args, **kwargs):
            sleeps.append(delay)
            if len(sleeps) == 1:
                crawler.rate_limit_tripped_hosts.add(host_key(base))
            await real_sleep(0)

        monkeypatch.setattr(asyncio, 'sleep', fake_sleep)

        async def run():
            nonlocal crawler
            async with Crawler(base, ignore_robots=True) as crawler:
                return await crawler._fetch_page(f'{base}/page')

        crawler = None
        result = asyncio.run(run())

        assert result is not None
        assert result['status'] == 429
        assert result['rate_limited'] is True
