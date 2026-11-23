# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""A cancelled scan must stop the analysis worker at a stage boundary.

Historic bug: asyncio.to_thread keeps running after the task is cancelled,
so the worker's add_issue committed after delete_scan (orphan rows) or hit
a connection the caller had already closed (ProgrammingError on a closed
database).
"""
import asyncio
import threading
import time

import pytest

from core import pipeline
from core.net_guard import NetworkGuard
from database import Database


def _page(html, url='https://example.com'):
    return {'url': url, 'base_url': url, 'html': html, 'status': 200,
            'links': [], 'resources': []}


class _FakeCrawler:
    robots_skipped_count = 0
    robots_skipped_urls = set()
    robots_server_error_status = None
    robots_skipped_sources = {}
    rate_limit_tripped_hosts = set()
    unvisited_due_to_rate_limit = set()

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def crawl(self, max_pages=1000):
        return [_page('<html><head><title>T</title></head>'
                      '<body><h1>H</h1></body></html>')]


def test_cancel_during_page_modules_stops_the_worker(
        tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'Crawler', _FakeCrawler)
    thread_errors = []
    original_hook = threading.excepthook

    def capture(args):
        thread_errors.append(args)
        original_hook(args)

    threading.excepthook = capture
    try:
        a_started = threading.Event()
        b_ran = threading.Event()
        db = Database(db_path=str(tmp_path / 'scan.db'))

        class ModuleA:
            def analyze(self, scan_id, crawled_pages):
                a_started.set()
                # Slow enough that the cancel lands mid-module.
                time.sleep(0.5)
                db.add_issue(scan_id, 'thin_content', 'http://x', None,
                             'x', 'low')
                return []

        class ModuleB:
            def analyze(self, scan_id, crawled_pages):
                b_ran.set()
                return []

        monkeypatch.setattr(pipeline, '_page_modules',
                            lambda db: [ModuleA(), ModuleB()])

        async def run():
            task = asyncio.ensure_future(
                pipeline.run_scan_pipeline(
                    db, 'https://example.com', 10, True,
                    guard=NetworkGuard(False)))
            while not a_started.is_set():
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            # Give a runaway worker time to commit its late writes; then
            # close the connection the way the callers' finally blocks do.
            await asyncio.sleep(0.7)
            db.close()
            await asyncio.sleep(0.3)

        asyncio.run(run())
    finally:
        threading.excepthook = original_hook

    assert not b_ran.is_set(), 'module B ran after the cancel'
    assert not thread_errors, f'unhandled worker exceptions: {thread_errors}'

    import sqlite3
    check = sqlite3.connect(str(tmp_path / 'scan.db'))
    try:
        assert check.execute('SELECT COUNT(*) FROM scans').fetchone()[0] == 0
        assert check.execute('SELECT COUNT(*) FROM issues').fetchone()[0] == 0
        assert check.execute('SELECT COUNT(*) FROM pages').fetchone()[0] == 0
    finally:
        check.close()
