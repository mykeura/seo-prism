# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""
Canonical Tags Analysis Module

Analyzes canonical tags for SEO issues including:
- Missing canonical tags
- Canonical chains (circular or excessive)
- Canonicals to non-existent pages (404)
- Canonicals to redirected pages (301/302)
- Canonical URL variations (http/https, www/non-www)
- Self-canonicals (normal, just informational)
"""

from bs4 import BeautifulSoup
from core.soup import soup_for
from core.url_utils import is_local, normalize_url
from urllib.parse import urlparse, urljoin, urlunparse
from typing import List, Dict, Optional, Set


def _rel_is(value, expected: str) -> bool:
    """bs4 passes multi-valued rel attributes to callables token by token."""
    return isinstance(value, str) and value.strip().lower() == expected


class CanonicalTagsModule:
    """Analyzes canonical tags for SEO issues."""
    
    def __init__(self, db):
        """
        Initialize the canonical tags module.

        Args:
            db: Database instance
        """
        self.db = db

    def _report(self, issues: List[Dict], scan_id: int, issue: Dict) -> None:
        """
        Register an issue: append it to the result list and persist it to
        the database, so canonical findings are counted AND visible in every
        output (web, CLI, JSON, reports). Tolerates db=None for unit tests.

        Args:
            issues: Accumulated issue list
            scan_id: Scan ID
            issue: Issue dictionary
        """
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
    
    def analyze(self, scan_id: int, crawled_pages: List[Dict]) -> List[Dict]:
        """
        Analyze canonical tags across all pages.
        
        Args:
            scan_id: Scan ID
            crawled_pages: List of crawled pages with HTML content
        
        Returns:
            List of canonical issues found
        """
        issues = []
        
        canonical_map = {}
        page_status_map = {}
        
        for page in crawled_pages:
            url = page.get('url', '')
            status = page.get('status', 0)
            normalized_page_url = self._normalize_url(url)

            # Both the status map and the canonical map use the same
            # normalized form; mixing raw and normalized keys made the 404
            # lookup miss whenever a crawled URL contained uppercase letters.
            page_status_map[normalized_page_url] = status

            # The crawler attributes a redirected page's content to its final
            # URL and keeps the requested URL as metadata. Register the hop
            # under the requested URL so a canonical pointing at it is
            # reported as a redirect instead of silently ignored.
            requested_url = page.get('requested_url')
            redirect_status = page.get('redirect_status')
            if requested_url and redirect_status is not None:
                normalized_requested = self._normalize_url(requested_url)
                if normalized_requested != normalized_page_url:
                    page_status_map[normalized_requested] = redirect_status

            # Only extract canonical if page has HTML (reuses the shared
            # soup cache instead of re-parsing the HTML a second time)
            soup = soup_for(page)
            if soup:
                canonical_tag = self._first_canonical(soup)
                if canonical_tag and canonical_tag.get('href'):
                    # Resolve relatives against the raw effective base:
                    # 'url' is normalized (trailing slash dropped), so
                    # urljoin('ex.com/blog', 'post-2') would escape /blog/.
                    try:
                        canonical_map[normalized_page_url] = self._normalize_url(
                            urljoin(page.get('base_url') or url,
                                    canonical_tag.get('href', '').strip())
                        )
                    except ValueError:
                        # A malformed href (e.g. a broken IPv6 literal)
                        # cannot be resolved or normalized: the page
                        # contributes no canonical-map entry instead of
                        # aborting the whole analysis.
                        continue
        
        visited_canonicals: Set[str] = set()
        
        for page in crawled_pages:
            if page.get('html'):
                soup = soup_for(page)
                canonical_tag = self._first_canonical(soup)
                
                page_url = page['url']
                
                if not canonical_tag:
                    if self._should_have_canonical(page):
                        self._report(issues, scan_id, {
                            'issue_type': 'missing_canonical',
                            'url': page_url,
                            'source_page': page_url,
                            'description': 'Page is missing canonical tag',
                            'severity': 'low'
                        })
                    continue

                canonical_href = canonical_tag.get('href', '').strip()
                if not canonical_href:
                    self._report(issues, scan_id, {
                        'issue_type': 'empty_canonical',
                        'url': page_url,
                        'source_page': page_url,
                        'description': 'Canonical tag has empty href attribute',
                        'severity': 'medium'
                    })
                    continue
                
                try:
                    canonical_url = urljoin(page.get('base_url') or page_url,
                                            canonical_href)
                    normalized_canonical = self._normalize_url(canonical_url)
                except ValueError:
                    # A malformed href is a real canonical defect: report it
                    # instead of skipping the whole page in silence.
                    self._report(issues, scan_id, {
                        'issue_type': 'canonical_invalid_href',
                        'url': page_url,
                        'source_page': page_url,
                        'description': f'Canonical tag has an unresolvable href: {canonical_href}',
                        'severity': 'medium'
                    })
                    continue

                normalized_page_url = self._normalize_url(page_url)
                
                if normalized_canonical == normalized_page_url:
                    continue
                
                if normalized_canonical in canonical_map:
                    target_canonical_normalized = canonical_map[normalized_canonical]
                    
                    if target_canonical_normalized == normalized_page_url:
                        self._report(issues, scan_id, {
                            'issue_type': 'canonical_chain',
                            'url': page_url,
                            'source_page': page_url,
                            'description': f'Circular canonical chain detected: {page_url} → {canonical_url} → {page_url}',
                            'severity': 'high'
                        })
                    elif len(self._trace_canonical_chain(
                            canonical_map, normalized_page_url, visited=set())) > 2:
                        self._report(issues, scan_id, {
                            'issue_type': 'canonical_chain',
                            'url': page_url,
                            'source_page': page_url,
                            'description': f'Excessive canonical chain detected: {self._format_chain(canonical_map, normalized_page_url)}',
                            'severity': 'high'
                        })
                
                target_status = page_status_map.get(normalized_canonical)

                if target_status is not None and target_status >= 400:
                    self._report(issues, scan_id, {
                        'issue_type': 'canonical_to_404',
                        'url': page_url,
                        'source_page': page_url,
                        'description': f'Canonical points to non-existent page ({target_status}): {canonical_url}',
                        'severity': 'high'
                    })

                elif target_status == 0:
                    # Status 0 is a connection-level failure (dead host,
                    # DNS, refused or broken TLS), not an HTTP error, so
                    # canonical_to_404 never fires for it — and
                    # broken_links skips 'canonical' resources, leaving
                    # this defect unreported by anyone.
                    self._report(issues, scan_id, {
                        'issue_type': 'canonical_unreachable',
                        'url': page_url,
                        'source_page': page_url,
                        'description': f'Canonical points to unreachable URL (connection failed): {canonical_url}',
                        'severity': 'high'
                    })

                elif target_status is not None and 300 <= target_status < 400:
                    self._report(issues, scan_id, {
                        'issue_type': 'canonical_to_redirect',
                        'url': page_url,
                        'source_page': page_url,
                        'description': f'Canonical points to redirected page ({target_status}): {canonical_url}',
                        'severity': 'medium'
                    })

                elif not self._is_development_environment(page_url):
                    if self._has_url_variation(page_url, canonical_url):
                        variation_type = self._get_variation_type(page_url, canonical_url)
                        self._report(issues, scan_id, {
                            'issue_type': 'canonical_url_variation',
                            'url': page_url,
                            'source_page': page_url,
                            'description': f'Canonical points to URL with {variation_type}: {canonical_url}',
                            'severity': 'low'
                        })
        
        return issues
    
    @staticmethod
    def _first_canonical(soup) -> Optional:
        """First <link rel=canonical> carrying a non-empty href.

        A leading empty canonical must not shadow a valid one declared
        later; when every tag is empty the first is returned so the page
        is still reported as empty_canonical.
        """
        tags = soup.find_all('link', rel=lambda v: _rel_is(v, 'canonical'))
        if not tags:
            return None
        for tag in tags:
            if tag.get('href', '').strip():
                return tag
        return tags[0]

    def _extract_canonical(self, html: str, page_url: str) -> str:
        """
        Extract canonical URL from HTML.
        
        Args:
            html: HTML content
            page_url: Page URL for resolving relative URLs
        
        Returns:
            Canonical URL or None
        """
        soup = BeautifulSoup(html, 'html.parser')
        canonical_tag = soup.find('link', rel=lambda v: _rel_is(v, 'canonical'))
        if canonical_tag and canonical_tag.get('href'):
            href = canonical_tag.get('href', '').strip()
            return urljoin(page_url, href)
        return None
    
    def _should_have_canonical(self, page: Dict) -> bool:
        """
        Determine if page should have canonical tag.
        
        Args:
            page: Page dictionary
        
        Returns:
            True if page should have canonical
        """
        return True
    
    def _is_development_environment(self, url: str) -> bool:
        """
        Check if URL is in development environment.
        
        Args:
            url: URL to check
        
        Returns:
            True if development environment
        """
        # is_local() parses the hostname as an IP literal: '172.x' only
        # counts for 172.16-31 and 'localhost' matches exactly, unlike the
        # old substring checks that also flagged mylocalhost.com and any
        # public 172.x address.
        return is_local(url)
    
    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for comparison.
        
        Args:
            url: URL to normalize
        
        Returns:
            Normalized URL
        """
        # Delegate to the shared helper: it also drops redundant default
        # ports, so 'https://ex.com:443/page' equals 'https://ex.com/page'.
        return normalize_url(url)
    
    def _has_url_variation(self, url1: str, url2: str) -> bool:
        """
        Check if URLs are variations of each other.
        
        Args:
            url1: First URL
            url2: Second URL
        
        Returns:
            True if URLs are variations
        """
        parsed1 = urlparse(url1)
        parsed2 = urlparse(url2)
        
        if parsed1.path != parsed2.path or parsed1.query != parsed2.query:
            return False
        
        hostname1 = parsed1.hostname or ''
        hostname2 = parsed2.hostname or ''
        
        if hostname1.replace('www.', '') == hostname2.replace('www.', ''):
            return True
        
        if parsed1.scheme != parsed2.scheme:
            return hostname1.replace('www.', '') == hostname2.replace('www.', '')
        
        return False
    
    def _get_variation_type(self, url1: str, url2: str) -> str:
        """
        Get the type of variation between URLs.
        
        Args:
            url1: First URL
            url2: Second URL
        
        Returns:
            Type of variation
        """
        parsed1 = urlparse(url1)
        parsed2 = urlparse(url2)
        
        hostname1 = parsed1.hostname or ''
        hostname2 = parsed2.hostname or ''
        
        if 'www.' in hostname1 or 'www.' in hostname2:
            if hostname1.replace('www.', '') == hostname2.replace('www.', ''):
                return 'www/non-www variation'
        
        if (parsed1.scheme != parsed2.scheme
                and hostname1.replace('www.', '') == hostname2.replace('www.', '')):
            return 'http/https variation'
        
        return 'URL variation'
    
    def _trace_canonical_chain(self, canonical_map: Dict, start_url: str, visited: Set[str], depth: int = 0) -> List[str]:
        """
        Trace canonical chain to detect circular or excessive chains.
        
        Args:
            canonical_map: Mapping of URLs to their canonicals
            start_url: Starting URL
            visited: Set of visited URLs
            depth: Current depth (max 5)
        
        Returns:
            List of URLs in the chain
        """
        if depth > 5 or start_url in visited:
            return []
        
        visited.add(start_url)
        
        if start_url not in canonical_map:
            return [start_url]
        
        target = canonical_map[start_url]
        if target == start_url:
            return [start_url]
        
        chain = [start_url]
        chain.extend(self._trace_canonical_chain(canonical_map, target, visited.copy(), depth + 1))
        
        return chain
    
    def _format_chain(self, canonical_map: Dict, start_url: str) -> str:
        """
        Format canonical chain for display.
        
        Args:
            canonical_map: Mapping of URLs to their canonicals
            start_url: Starting URL
        
        Returns:
            Formatted chain string
        """
        chain = self._trace_canonical_chain(canonical_map, start_url, set())
        return ' → '.join(chain)