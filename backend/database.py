# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import List, Dict, Optional

from core.issues import count_actionable_issues
from modules.seo_grade import SEOGradeCalculator


def _iso_utc(value: str) -> str:
    """Return an ISO timestamp with a zone, converting legacy naive rows.

    Older scans stored a naive ``datetime.now()`` (server local time); new
    scans store UTC with an explicit offset. Converting on read keeps the
    API contract uniform without rewriting existing databases.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(timezone.utc).isoformat()


# Anchored to this file so the default history is the same for the CLI,
# the API and the MCP server no matter the working directory. A bare
# 'scans.db' would resolve against the cwd and split the history.
DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'scans.db')


class Database:
    """SQLite database for storing scan results."""

    @staticmethod
    def resolve_path(db_path: Optional[str] = None) -> str:
        """DB file to open: explicit arg, else SEO_PRISM_DB_PATH, else default."""
        if db_path:
            return db_path
        env_path = os.environ.get('SEO_PRISM_DB_PATH', '').strip()
        if env_path:
            return env_path
        return DEFAULT_DB_PATH

    def __init__(self, db_path: Optional[str] = None):
        """
        Initialize database connection.

        Args:
            db_path: Path to SQLite database file; when omitted, the
                SEO_PRISM_DB_PATH environment variable or the default
                next to this file is used.
        """
        self.db_path = self.resolve_path(db_path)
        self.conn = None
        self._connect()
        self._create_tables()
    
    def _connect(self):
        """Establish database connection."""
        # The scan pipeline runs its CPU-bound analysis in a worker thread
        # while using the same connection. Access stays sequential (the event
        # loop awaits the worker before touching it again), so relaxing the
        # thread check is safe; each request owns its own Database instance.
        # Writers serialise on the DB: a large store_crawled_pages commit in
        # one scan must not make a concurrent scan's 5s default timeout blow
        # up with 'database is locked'.
        self.conn = sqlite3.connect(
            self.db_path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        # WAL + synchronous=NORMAL: each add_issue commit stops costing a full
        # fsync (~7.7ms -> ~0.07ms measured). Under WAL, synchronous=NORMAL only
        # risks the last transactions on power loss, never on process crash.
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=NORMAL')
    
    def _create_tables(self):
        """Create database tables if they don't exist."""
        cursor = self.conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                total_pages INTEGER DEFAULT 0,
                total_issues INTEGER DEFAULT 0,
                crawl_status TEXT,
                analysis_complete INTEGER NOT NULL DEFAULT 0
            )
        ''')

        # Add missing columns in place, serializing migrations across
        # connections and rechecking the schema after taking the writer lock.
        columns = {row[1] for row in cursor.execute('PRAGMA table_info(scans)')}
        if not {'crawl_status', 'analysis_complete'}.issubset(columns):
            cursor.execute('BEGIN IMMEDIATE')
            try:
                columns = {row[1] for row in cursor.execute('PRAGMA table_info(scans)')}
                if 'crawl_status' not in columns:
                    cursor.execute('ALTER TABLE scans ADD COLUMN crawl_status TEXT')
                if 'analysis_complete' not in columns:
                    # Legacy successful scans have at least one HTML page.
                    # Rows with zero pages never reached final publication.
                    # Keep them on disk, but do not surface phantom reports.
                    cursor.execute('ALTER TABLE scans ADD COLUMN '
                                   'analysis_complete INTEGER NOT NULL DEFAULT 0')
                    cursor.execute('UPDATE scans SET analysis_complete = 1 '
                                   'WHERE total_pages > 0')
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                status INTEGER NOT NULL,
                html TEXT,
                FOREIGN KEY (scan_id) REFERENCES scans (id)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page_id INTEGER NOT NULL,
                target_url TEXT NOT NULL,
                source_url TEXT NOT NULL,
                FOREIGN KEY (page_id) REFERENCES pages (id)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                issue_type TEXT NOT NULL,
                url TEXT NOT NULL,
                source_page TEXT,
                description TEXT,
                severity TEXT DEFAULT 'medium',
                FOREIGN KEY (scan_id) REFERENCES scans (id)
            )
        ''')
        
        self.conn.commit()
    
    def create_scan(self, url: str) -> int:
        """
        Create an unpublished scan record; readers only see finalized scans.
        
        Args:
            url: Target URL being scanned
        
        Returns:
            Scan ID
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'INSERT INTO scans (url, timestamp, analysis_complete) VALUES (?, ?, 0)',
            (url, datetime.now(timezone.utc).isoformat())
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def add_page(self, scan_id: int, url: str, status: int, html: Optional[str] = None) -> int:
        """
        Add a page to the scan.
        
        Args:
            scan_id: Scan ID
            url: Page URL
            status: HTTP status code
            html: Page HTML content (optional)
        
        Returns:
            Page ID
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'INSERT INTO pages (scan_id, url, status, html) VALUES (?, ?, ?, ?)',
            (scan_id, url, status, html)
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def add_link(self, page_id: int, target_url: str, source_url: str):
        """
        Add a link found on a page.
        
        Args:
            page_id: Page ID
            target_url: Target URL of the link
            source_url: Source page URL
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'INSERT INTO links (page_id, target_url, source_url) VALUES (?, ?, ?)',
            (page_id, target_url, source_url)
        )
        self.conn.commit()
    
    def store_crawled_pages(self, scan_id: int, crawled_pages: List[Dict]):
        """
        Store all crawled pages and their outgoing links in one transaction.
        
        Args:
            scan_id: Scan ID
            crawled_pages: List of page dicts with 'url', 'status', 'html' and 'links'
        """
        cursor = self.conn.cursor()
        for page in crawled_pages:
            cursor.execute(
                'INSERT INTO pages (scan_id, url, status, html) VALUES (?, ?, ?, ?)',
                (scan_id, page['url'], page['status'], page.get('html'))
            )
            page_id = cursor.lastrowid
            links = page.get('links', [])
            if links:
                cursor.executemany(
                    'INSERT INTO links (page_id, target_url, source_url) VALUES (?, ?, ?)',
                    [(page_id, link, page['url']) for link in links]
                )
        self.conn.commit()
    
    def add_issue(self, scan_id: int, issue_type: str, url: str, 
                  source_page: Optional[str] = None, description: Optional[str] = None,
                  severity: str = 'medium'):
        """
        Add an issue found during scan.
        
        Args:
            scan_id: Scan ID
            issue_type: Type of issue (e.g., 'broken_link', 'missing_title')
            url: URL where issue was found
            source_page: Source page URL (optional)
            description: Issue description (optional)
            severity: Issue severity (low/medium/high)
        """
        cursor = self.conn.cursor()
        cursor.execute(
            '''INSERT INTO issues (scan_id, issue_type, url, source_page, description, severity) 
               VALUES (?, ?, ?, ?, ?, ?)''',
            (scan_id, issue_type, url, source_page, description, severity)
        )
        self.conn.commit()
    
    def delete_scan(self, scan_id: int):
        """
        Delete a scan and every dependent row (pages, links, issues).

        Used when a pipeline fails after create_scan() so the history is
        not left with a phantom zero-page report graded as an F.
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'DELETE FROM links WHERE page_id IN '
            '(SELECT id FROM pages WHERE scan_id = ?)',
            (scan_id,)
        )
        cursor.execute('DELETE FROM pages WHERE scan_id = ?', (scan_id,))
        cursor.execute('DELETE FROM issues WHERE scan_id = ?', (scan_id,))
        cursor.execute('DELETE FROM scans WHERE id = ?', (scan_id,))
        self.conn.commit()

    def update_scan_totals(self, scan_id: int, total_pages: int, total_issues: int):
        """
        Atomically publish the scan with its final totals.
        
        Args:
            scan_id: Scan ID
            total_pages: Total pages scanned
            total_issues: Actionable issues found (info notices excluded)
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'UPDATE scans SET total_pages = ?, total_issues = ?, analysis_complete = 1 WHERE id = ?',
            (total_pages, total_issues, scan_id)
        )
        self.conn.commit()

    def store_crawl_status(self, scan_id: int, crawl_status: Dict) -> None:
        """Persist the crawl outcome (complete, stopped reason, unvisited).

        Stored as JSON on the scan row so a reloaded result can still warn
        that the report is partial.
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'UPDATE scans SET crawl_status = ? WHERE id = ?',
            (json.dumps(crawl_status), scan_id)
        )
        self.conn.commit()
    
    def get_scan_results(self, scan_id: int) -> Dict:
        """
        Get complete scan results.
        
        Args:
            scan_id: Scan ID
        
        Returns:
            Dictionary with scan results. 'pages' holds id/scan_id/url/status
            only; the stored HTML body is intentionally not returned.
        """
        cursor = self.conn.cursor()
        
        cursor.execute('SELECT * FROM scans WHERE id = ? AND analysis_complete = 1', (scan_id,))
        scan = cursor.fetchone()
        
        if not scan:
            return {}
        
        cursor.execute('SELECT * FROM issues WHERE scan_id = ?', (scan_id,))
        issues = [dict(row) for row in cursor.fetchall()]
        
        # Get pages. The html column is deliberately NOT selected: nothing
        # consumes it (the CLI --json payload and the MCP tool drop pages on
        # purpose, the frontend never reads it), and serving it meant 4-8 MB
        # of JSON per GET /results. The column stays in the table so a scan can
        # be re-analysed; select it explicitly if the raw bodies are needed.
        cursor.execute(
            'SELECT id, scan_id, url, status FROM pages WHERE scan_id = ?',
            (scan_id,)
        )
        pages = [dict(row) for row in cursor.fetchall()]

        scan_dict = dict(scan)
        # Internal publication state is not part of the public result schema.
        scan_dict.pop('analysis_complete', None)
        if 'timestamp' in scan_dict:
            scan_dict['timestamp'] = _iso_utc(scan_dict['timestamp'])
        # The column stores JSON text; the API/frontend want the object.
        raw_status = scan_dict.get('crawl_status')
        if isinstance(raw_status, str) and raw_status:
            try:
                scan_dict['crawl_status'] = json.loads(raw_status)
            except (TypeError, ValueError):
                scan_dict['crawl_status'] = None
        # Count from the issue rows instead of trusting the stored total:
        # info-level confirmations are not issues and older scans may have
        # been persisted with them included.
        scan_dict['total_issues'] = count_actionable_issues(issues)
        scan_dict['info_notices'] = len(issues) - scan_dict['total_issues']

        return {
            'scan': scan_dict,
            'issues': issues,
            'pages': pages
        }
    
    def get_latest_scan(self) -> Optional[Dict]:
        """
        Get the most recent scan results.
        
        Returns:
            Dictionary with scan results or None
        """
        cursor = self.conn.cursor()
        cursor.execute('SELECT id FROM scans WHERE analysis_complete = 1 ORDER BY id DESC LIMIT 1')
        result = cursor.fetchone()
        
        if result:
            return self.get_scan_results(result['id'])
        
        return None
    
    def list_scans(self, limit: int = 50) -> List[Dict]:
        """
        List recent scans, newest first.
        
        Args:
            limit: Maximum number of scans to return
        
        Returns:
            List of dicts with keys scan_id, url, scan_date (ISO string),
            grade_letter, grade_score and total_issues. Both the grade and
            the actionable issue count are recomputed from the stored page
            count and issue severities, so info-level notices are excluded
            even for scans persisted before this rule existed.
        """
        cursor = self.conn.cursor()
        cursor.execute(
            'SELECT id, url, timestamp, total_pages, total_issues '
            # id order (insertion order) rather than timestamp: rows written
            # before the UTC change hold a naive local timestamp, so string
            # comparison across the two formats is not chronological.
            'FROM scans WHERE analysis_complete = 1 ORDER BY id DESC LIMIT ?',
            (limit,)
        )
        rows = cursor.fetchall()
        
        calculator = SEOGradeCalculator()
        scans = []
        for row in rows:
            cursor.execute(
                'SELECT severity FROM issues WHERE scan_id = ?',
                (row['id'],)
            )
            issues = [{'severity': r['severity']} for r in cursor.fetchall()]
            grade = calculator.calculate_grade(row['total_pages'] or 0, issues)
            scans.append({
                'scan_id': row['id'],
                'url': row['url'],
                'scan_date': _iso_utc(row['timestamp']),
                'grade_letter': grade['grade'],
                'grade_score': grade['score'],
                'total_issues': count_actionable_issues(issues),
            })
        return scans
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()