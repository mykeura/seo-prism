# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Only finalized analysis reports are exposed, including after a crash."""
import asyncio
import contextlib
import functools
import http.server
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest

import api.main as main
from core.pipeline import StandardFilesModule
from database import Database


@pytest.mark.parametrize('has_crawl_status', [False, True])
def test_legacy_database_migrates_without_exposing_incomplete_rows(tmp_path, has_crawl_status):
    path = tmp_path / 'legacy.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE scans ('
                     'id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL, '
                     'timestamp DATETIME, total_pages INTEGER DEFAULT 0, '
                     'total_issues INTEGER DEFAULT 0'
                     + (', crawl_status TEXT' if has_crawl_status else '') + ')')
        conn.execute('INSERT INTO scans (id, url, timestamp, total_pages, total_issues) '
                     'VALUES (1, ?, ?, 3, 0), (2, ?, ?, 0, 4)',
                     ('https://old.example', '2026-01-01T00:00:00+00:00',
                      'https://interrupted.example', '2026-01-02T00:00:00+00:00'))
    for _ in range(2):
        db = Database(str(path))
        try:
            assert [scan['scan_id'] for scan in db.list_scans()] == [1]
            assert db.get_latest_scan()['scan']['id'] == 1
            assert db.get_scan_results(2) == {}
            assert db.conn.execute('SELECT COUNT(*) FROM scans').fetchone()[0] == 2
            assert 'analysis_complete' not in db.get_scan_results(1)['scan']
        finally:
            db.close()


def test_process_interruption_never_publishes_partial_report(tmp_path):
    path = tmp_path / 'crash.db'
    db = Database(str(path))
    try:
        previous = db.create_scan('https://previous.example')
        db.update_scan_totals(previous, 1, 0)
    finally:
        db.close()
    # Use a separate process to leave committed partial rows behind without
    # running Python cleanup, as on machine/process interruption.
    subprocess.run([sys.executable, '-c', '''
import os, sys
from database import Database
db = Database(sys.argv[1])
scan = db.create_scan('https://interrupted.example')
db.add_page(scan, 'https://interrupted.example', 200, '<html>partial</html>')
db.add_issue(scan, 'missing_title', 'https://interrupted.example')
os._exit(0)
''', str(path)], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)

    reader = Database(str(path))
    try:
        pending = reader.conn.execute(
            'SELECT id FROM scans WHERE analysis_complete = 0').fetchone()[0]
        assert reader.conn.execute('SELECT COUNT(*) FROM pages WHERE scan_id = ?',
                                   (pending,)).fetchone()[0] == 1
        assert reader.conn.execute('SELECT COUNT(*) FROM issues WHERE scan_id = ?',
                                   (pending,)).fetchone()[0] == 1
        assert reader.get_scan_results(pending) == {}
        assert reader.get_latest_scan()['scan']['id'] == previous
        assert [scan['scan_id'] for scan in reader.list_scans()] == [previous]
    finally:
        reader.close()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def test_history_and_results_hide_a_running_scan_until_publication(tmp_path, monkeypatch):
    path = tmp_path / 'scans.db'
    monkeypatch.setenv('SEO_PRISM_DB_PATH', str(path))
    monkeypatch.delenv('SEO_PRISM_API_KEY', raising=False)
    monkeypatch.delenv('SEO_PRISM_BLOCK_PRIVATE_TARGETS', raising=False)
    previous_db = Database()
    previous = previous_db.create_scan('https://previous.example')
    previous_db.update_scan_totals(previous, 2, 0)
    previous_db.close()

    web_root = tmp_path / 'site'
    web_root.mkdir()
    (web_root / 'index.html').write_text('<html><head><title>Home</title></head>'
                                       '<body><h1>Home</h1></body></html>')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
        functools.partial(_QuietHandler, directory=str(web_root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{server.server_address[1]}'

    async def scenario():
        paused = asyncio.Event()
        resume = asyncio.Event()
        pending = None

        async def pause_standard_files(self, scan_id, base_url):
            nonlocal pending
            pending = scan_id
            paused.set()
            await resume.wait()
            return []

        monkeypatch.setattr(StandardFilesModule, 'analyze', pause_standard_files)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            scan_task = asyncio.create_task(client.post('/scan', json={'url': url}))
            try:
                await asyncio.wait_for(paused.wait(), timeout=10)
                assert (await client.get('/results')).json()['scan']['id'] == previous
                assert (await client.get(f'/results/{pending}')).status_code == 404
                pre = (await client.get('/scans')).json()['scans']
                assert [scan['scan_id'] for scan in pre] == [previous]
                resume.set()
                response = await asyncio.wait_for(scan_task, timeout=10)
                assert response.status_code == 200
                assert response.json()['scan_id'] == pending
                after = (await client.get('/scans')).json()['scans']
                assert [scan['scan_id'] for scan in after] == [pending, previous]
                result = (await client.get(f'/results/{pending}')).json()
                assert result['scan']['total_pages'] == 1
                assert result['scan']['total_issues'] == response.json()['total_issues']
                assert (await client.get('/results')).json()['scan']['id'] == pending
            finally:
                resume.set()
                if not scan_task.done():
                    scan_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await scan_task

    try:
        asyncio.run(scenario())
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
