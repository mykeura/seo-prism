# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Response-code and crawl findings reported at site level.

Screaming Frog exposes these under "Response Codes": internal links that
hit a redirect instead of a final URL, URLs the crawler never fetched
because robots.txt forbids them, and http:// references on an https site.
They are not broken links — broken_links reports final statuses only —
so they live in their own module to avoid double-reporting.
"""

from typing import Dict, List, Optional
from urllib.parse import urlparse

from core.url_utils import normalize_url
from database import Database


class ResponseCodesModule:
    """Reports redirect, robots-blocked and insecure-HTTP crawl findings."""

    def __init__(self, db: Database):
        """
        Initialize the Response Codes module.

        Args:
            db: Database instance
        """
        self.db = db

    def _report(self, issues: List[Dict], scan_id: int, issue: Dict) -> None:
        """Append an issue and persist it; tolerates db=None in unit tests."""
        issues.append(issue)
        if self.db:
            self.db.add_issue(
                scan_id=scan_id,
                issue_type=issue['issue_type'],
                url=issue['url'],
                source_page=issue['source_page'],
                description=issue['description'],
                severity=issue['severity']
            )

    @staticmethod
    def _anchor_sources(crawled_pages: List[Dict]) -> Dict[str, List[str]]:
        """Normalized anchor target -> pages that link it, in crawl order."""
        sources: Dict[str, List[str]] = {}
        for page in crawled_pages:
            page_url = page['url']
            for resource in page.get('resources') or []:
                if resource.get('type') != 'anchor':
                    continue
                try:
                    target = normalize_url(resource['url'])
                except ValueError:
                    continue
                seen = sources.setdefault(target, [])
                if page_url not in seen:
                    seen.append(page_url)
        return sources

    def analyze(self, scan_id: int, crawled_pages: List[Dict], base_url: str,
                robots_skipped: Optional[Dict[str, Optional[str]]] = None
                ) -> List[Dict]:
        """
        Emit one issue per redirecting / blocked / insecure internal URL.

        Args:
            scan_id: Scan ID
            crawled_pages: List of crawled page results
            base_url: Scan target URL
            robots_skipped: {normalized URL: first linking page} collected
                by the crawler for URLs robots.txt disallowed

        Returns:
            List of issues found
        """
        issues = []
        anchor_sources = self._anchor_sources(crawled_pages)
        try:
            root = normalize_url(base_url)
        except ValueError:
            root = base_url

        # Internal links whose target answers 3xx instead of content: one
        # issue per redirecting URL (not per link — that is the noise SF
        # collapses into a single row per redirected URL).
        seen_redirects = set()
        for page in crawled_pages:
            redirecting = (page.get('requested_url')
                           or (page['url'] if page.get('is_redirect') else None))
            if not redirecting or redirecting in seen_redirects:
                continue
            status = page.get('redirect_status')
            if status is None and page.get('is_redirect'):
                status = page.get('status')
            if status is None or not (300 <= status < 400):
                continue
            if redirecting == root:
                # The scan target itself redirecting is not a finding about
                # the site's internal links.
                continue
            seen_redirects.add(redirecting)
            final_url = page.get('final_url') or page['url']
            sources = anchor_sources.get(redirecting, [])
            count = len(sources)
            description = (
                f'Internal link redirects (HTTP {status}) to {final_url}; '
                f'linked from {count} page{"s" if count != 1 else ""}')
            self._report(issues, scan_id, {
                'issue_type': 'internal_redirect',
                'url': redirecting,
                'source_page': sources[0] if sources else None,
                'description': description,
                'severity': 'low'
            })

        # Internal URLs that were linked but never crawled because
        # robots.txt disallows them.
        for skipped_url, source_page in (robots_skipped or {}).items():
            if skipped_url == root:
                # A disallowed scan target aborts the pipeline before this
                # module ever runs; guard anyway.
                continue
            self._report(issues, scan_id, {
                'issue_type': 'blocked_by_robots',
                'url': skipped_url,
                'source_page': source_page,
                'description': 'Internal URL is linked but robots.txt '
                               'disallows crawling it',
                'severity': 'low'
            })

        # http:// references on an https site: browsers flag them as
        # insecure, and they often betray stale absolute URLs.
        try:
            base_parsed = urlparse(base_url)
        except ValueError:
            base_parsed = None
        if base_parsed and base_parsed.scheme == 'https':
            base_host = (base_parsed.hostname or '').lower()
            if base_host.startswith('www.'):
                base_host = base_host[4:]
            seen_insecure = set()
            for page in crawled_pages:
                for resource in page.get('resources') or []:
                    resource_url = resource.get('url', '')
                    if not resource_url.lower().startswith('http://'):
                        continue
                    try:
                        parsed = urlparse(resource_url)
                        normalized = normalize_url(resource_url)
                    except ValueError:
                        continue
                    host = (parsed.hostname or '').lower()
                    if host.startswith('www.'):
                        host = host[4:]
                    if host != base_host or normalized in seen_insecure:
                        continue
                    seen_insecure.add(normalized)
                    self._report(issues, scan_id, {
                        'issue_type': 'insecure_http_link',
                        'url': resource_url,
                        'source_page': resource.get('source') or page['url'],
                        'description': 'Internal URL is referenced over '
                                       'insecure http:// on an https site',
                        'severity': 'medium'
                    })

        return issues
