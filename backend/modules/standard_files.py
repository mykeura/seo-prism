# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import aiohttp
from typing import List, Dict, Optional
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from core.crawler import _USER_AGENT
from core.net_guard import NetworkGuard, build_connector
from core.robots import _MAX_ROBOTS_BYTES, read_text_capped
from database import Database

# The module's requests used to go out with aiohttp's default UA, which
# WAFs routinely 403; identify as the crawler itself.
_HEADERS = {'User-Agent': _USER_AGENT}


class StandardFilesModule:
    """Module to detect standard web files: robots.txt, sitemap.xml, security.txt, llms.txt"""
    
    def __init__(self, db: Database, guard: Optional[NetworkGuard] = None,
                 user_agent: Optional[str] = None):
        """
        Initialize the Standard Files module.

        Args:
            db: Database instance
            guard: Optional SSRF guard for every file request
            user_agent: Resolved User-Agent header; the module's fetches
                identify exactly like the crawl that produced them
        """
        self.db = db
        self.guard = guard or NetworkGuard(False)
        self._headers = dict(_HEADERS)
        if user_agent:
            self._headers['User-Agent'] = user_agent
    
    async def analyze(self, scan_id: int, base_url: str) -> List[Dict]:
        """
        Analyze website for standard files.
        
        Args:
            scan_id: Scan ID
            base_url: Base URL of the website
        
        Returns:
            List of standard files found
        """
        issues = []
        
        try:
            parsed = urlparse(base_url)
            scheme = parsed.scheme or 'https'
            domain = parsed.hostname
            port = parsed.port
            
            if not domain:
                return issues

            # IPv6 literals need brackets when rebuilt into URLs.
            host = f'[{domain}]' if ':' in domain else domain

            if port and ((scheme == 'http' and port != 80) or (scheme == 'https' and port != 443)):
                base_domain = f"{scheme}://{host}:{port}"
            else:
                base_domain = f"{scheme}://{host}"
            
        except Exception:
            return issues
        
        async with aiohttp.ClientSession(
                connector=build_connector(self.guard)) as session:
            robots_url = f"{base_domain}/robots.txt"
            robots_state = await self._check_file_with_fallback(session, robots_url)
            if robots_state is True:
                issue = {
                    'issue_type': 'robots_txt_found',
                    'url': robots_url,
                    'source_page': base_url,
                    'description': 'robots.txt file found',
                    'severity': 'info'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='robots_txt_found',
                    url=robots_url,
                    source_page=base_url,
                    description='robots.txt file found',
                    severity='info'
                )
            elif robots_state is False:
                issue = {
                    'issue_type': 'missing_robots_txt',
                    'url': base_url,
                    'source_page': base_url,
                    'description': 'robots.txt file not found - recommended for SEO',
                    'severity': 'low'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_robots_txt',
                    url=base_url,
                    source_page=base_url,
                    description='robots.txt file not found - recommended for SEO',
                    severity='low'
                )
            
            security_url = f"{base_domain}/.well-known/security.txt"
            security_alt_url = f"{base_domain}/security.txt"
            
            security_state = await self._check_file_with_fallback(session, security_url)
            if security_state is True:
                found_url = security_url
                alt_state = None
            else:
                alt_state = await self._check_file_with_fallback(
                    session, security_alt_url)
                found_url = security_alt_url if alt_state is True else None

            if found_url:
                issue = {
                    'issue_type': 'security_txt_found',
                    'url': found_url,
                    'source_page': base_url,
                    'description': 'security.txt file found',
                    'severity': 'info'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='security_txt_found',
                    url=found_url,
                    source_page=base_url,
                    description='security.txt file found',
                    severity='info'
                )
            elif security_state is False and alt_state is False:
                # Both locations gave a definitive "not here"; an
                # inconclusive answer at either means no verdict.
                issue = {
                    'issue_type': 'missing_security_txt',
                    'url': base_url,
                    'source_page': base_url,
                    'description': 'security.txt file not found - optional but recommended for security',
                    'severity': 'info'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_security_txt',
                    url=base_url,
                    source_page=base_url,
                    description='security.txt file not found - optional but recommended for security',
                    severity='info'
                )
            
            llms_url = f"{base_domain}/llms.txt"
            llms_state = await self._check_file_with_fallback(session, llms_url)
            if llms_state is True:
                issue = {
                    'issue_type': 'llms_txt_found',
                    'url': llms_url,
                    'source_page': base_url,
                    'description': 'llms.txt file found - helps AI models understand your site',
                    'severity': 'info'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='llms_txt_found',
                    url=llms_url,
                    source_page=base_url,
                    description='llms.txt file found - helps AI models understand your site',
                    severity='info'
                )
            elif llms_state is False:
                issue = {
                    'issue_type': 'missing_llms_txt',
                    'url': base_url,
                    'source_page': base_url,
                    'description': 'llms.txt file not found - optional but recommended for AI discoverability',
                    'severity': 'info'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_llms_txt',
                    url=base_url,
                    source_page=base_url,
                    description='llms.txt file not found - optional but recommended for AI discoverability',
                    severity='info'
                )
            
            sitemaps, sitemaps_inconclusive = await self._find_sitemaps(
                session, base_url, base_domain)
            if sitemaps:
                for sitemap_url in sitemaps:
                    issue = {
                        'issue_type': 'sitemap_found',
                        'url': sitemap_url,
                        'source_page': base_url,
                        'description': 'sitemap file found',
                        'severity': 'info'
                    }
                    issues.append(issue)
                    self.db.add_issue(
                        scan_id=scan_id,
                        issue_type='sitemap_found',
                        url=sitemap_url,
                        source_page=base_url,
                        description='sitemap file found',
                        severity='info'
                    )
            elif not sitemaps_inconclusive:
                issue = {
                    'issue_type': 'missing_sitemap',
                    'url': base_url,
                    'source_page': base_url,
                    'description': 'No sitemap found - highly recommended for SEO',
                    'severity': 'medium'
                }
                issues.append(issue)
                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type='missing_sitemap',
                    url=base_url,
                    source_page=base_url,
                    description='No sitemap found - highly recommended for SEO',
                    severity='medium'
                )
        
        return issues
    
    # A file counts as "missing" only when the server gave a definitive
    # answer: 404/410, or a 200 that serves the SPA shell instead of the
    # file. Anything else — 429, 5xx, network errors, timeouts — means the
    # check could not verify the file and must not fabricate a missing_*
    # finding (a throttled site is not a site without robots.txt).
    _MISSING_STATUSES = (404, 410)

    async def _check_file_with_fallback(
            self, session: aiohttp.ClientSession, url: str) -> Optional[bool]:
        """
        Check if a file exists at the given URL with fallback from HEAD to GET request.

        Args:
            session: aiohttp session
            url: URL to check

        Returns:
            True if the file exists, False if the server definitively said
            it does not (404/410 or a 200 SPA shell), None when the check
            was inconclusive (429/5xx/network/timeout)
        """
        try:
            async with session.head(url, headers=self._headers,
                                    timeout=aiohttp.ClientTimeout(total=10),
                                    allow_redirects=True) as response:
                if (response.status == 200
                        and not self._is_html_shell(response)):
                    return True
        except Exception:
            pass
        try:
            async with session.get(url, headers=self._headers,
                                   timeout=aiohttp.ClientTimeout(total=10),
                                   allow_redirects=True) as response:
                if (response.status == 200
                        and not self._is_html_shell(response)):
                    return True
                if (response.status in self._MISSING_STATUSES
                        or response.status == 200):
                    return False
                return None
        except Exception:
            return None

    @staticmethod
    def _is_html_shell(response) -> bool:
        """Catch-all SPAs answer 200 text/html for every path; that is not a file."""
        content_type = response.headers.get('Content-Type', '').lower()
        return ('text/html' in content_type
                or 'application/xhtml+xml' in content_type)
    
    async def _find_sitemaps(self, session: aiohttp.ClientSession,
                             base_url: str, base_domain: str
                             ) -> tuple[List[str], bool]:
        """
        Find all sitemap files for the website.

        Args:
            session: aiohttp session
            base_url: Base URL of the website
            base_domain: Base domain (scheme://domain)

        Returns:
            (sitemap URLs, inconclusive) — inconclusive is True when any
            probe could not verify its target (429/5xx/network), so an
            empty list means "unverifiable", not "no sitemap"
        """
        sitemaps = []
        inconclusive = False
        
        # Common sitemap filenames to check (prioritize Astro format).
        # Covers the documented/known generator conventions:
        # - sitemap-index.xml: @astrojs/sitemap
        # - sitemap_index.xml / sitemap_index.xml.gz: Yoast (WordPress)
        # - wp-sitemap.xml: WordPress core (>= 5.5)
        # - sitemapindex.xml: generators without separator
        # - sitemap/sitemap.xml: some CMSs (Shopware and others)
        # - .well-known/sitemap.xml: well-known URI location (RFC 9309 ecosystem)
        common_sitemap_names = [
            'sitemap-index.xml',  # Astro format (highest priority)
            'sitemap_index.xml',  # Alternative format
            'sitemap.xml',
            'wp-sitemap.xml',  # WordPress core (>= 5.5)
            'sitemapindex.xml',  # No-separator variant
            'sitemap/sitemap.xml',  # Subdirectory location
            '.well-known/sitemap.xml',  # Well-known URI location
            'sitemap_index.xml.gz',
            'sitemap.xml.gz',
            'sitemap-index.xml.gz',
            'sitemap1.xml',
            'sitemap1.xml.gz',
            'posts-sitemap.xml',
            'page-sitemap.xml'
        ]
        
        for sitemap_name in common_sitemap_names:
            sitemap_url = f"{base_domain}/{sitemap_name}"
            state = await self._check_file_with_fallback(session, sitemap_url)
            if state is True:
                if sitemap_url not in sitemaps:
                    sitemaps.append(sitemap_url)
            elif state is None:
                inconclusive = True
        
        robots_url = f"{base_domain}/robots.txt"
        try:
            async with session.get(robots_url, headers=self._headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status == 200:
                    content = await read_text_capped(response,
                                                     _MAX_ROBOTS_BYTES)
                    for line in content.split('\n'):
                        line = line.strip()
                        if line.lower().startswith('sitemap:'):
                            sitemap_url = line.split(':', 1)[1].strip()
                            if sitemap_url:
                                if sitemap_url.startswith('/'):
                                    sitemap_url = f"{base_domain}{sitemap_url}"
                                elif not sitemap_url.startswith(('http://', 'https://')):
                                    sitemap_url = urljoin(base_domain, sitemap_url)

                                if sitemap_url not in sitemaps:
                                    state = await self._check_file_with_fallback(
                                        session, sitemap_url)
                                    if state is True:
                                        sitemaps.append(sitemap_url)
                                    elif state is None:
                                        inconclusive = True
                elif response.status not in self._MISSING_STATUSES:
                    # A throttled or erroring robots.txt could still carry
                    # Sitemap: lines we never saw.
                    inconclusive = True
        except Exception:
            inconclusive = True
        
        try:
            async with session.get(base_url, headers=self._headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status == 200:
                    content_type = response.headers.get(
                        'Content-Type', '').lower()
                    if ('text/html' in content_type
                            or 'application/xhtml+xml' in content_type):
                        html = await response.text()
                        soup = BeautifulSoup(html, 'html.parser')

                        for link in soup.find_all('link', rel=lambda x: x and 'sitemap' in x.lower()):
                            href = link.get('href', '').strip()
                            if href:
                                absolute_url = urljoin(base_domain, href)
                                if absolute_url not in sitemaps:
                                    state = await self._check_file_with_fallback(
                                        session, absolute_url)
                                    if state is True:
                                        sitemaps.append(absolute_url)
                                    elif state is None:
                                        inconclusive = True
                elif response.status not in self._MISSING_STATUSES:
                    inconclusive = True
        except Exception:
            inconclusive = True

        return sitemaps, inconclusive