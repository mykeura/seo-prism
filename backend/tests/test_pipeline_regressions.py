# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""A cancelled scan must not leave a phantom zero-page row in history."""
import asyncio

import pytest

from core import pipeline
from core.net_guard import NetworkGuard
from database import Database


def _page(html, url='https://example.com'):
    return {'url': url, 'base_url': url, 'html': html, 'status': 200,
            'links': [], 'resources': []}


def test_cancelled_scan_deletes_the_phantom_row(tmp_path, monkeypatch):
    class FakeCrawler:
        robots_skipped_count = 0
        robots_skipped_urls = set()
        robots_skipped_sources = {}
        rate_limit_tripped_hosts = set()
        unvisited_due_to_rate_limit = set()
        robots_server_error_status = None

        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def crawl(self, max_pages=1000):
            return [_page('<html><head><title>T</title></head>'
                          '<body><h1>H</h1></body></html>')]

    monkeypatch.setattr(pipeline, 'Crawler', FakeCrawler)
    db = Database(db_path=str(tmp_path / 'scan.db'))
    deleted = []
    original_delete = db.delete_scan

    def tracking_delete(scan_id):
        deleted.append(scan_id)
        return original_delete(scan_id)

    def cancel(*args, **kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(db, 'delete_scan', tracking_delete)
    monkeypatch.setattr(db, 'store_crawled_pages', cancel)

    async def run():
        return await pipeline.run_scan_pipeline(
            db, 'https://example.com', 10, True, guard=NetworkGuard(False))

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run())
    assert len(deleted) == 1
    db.close()
