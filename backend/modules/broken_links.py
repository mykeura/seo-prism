# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

from typing import List, Dict, Optional, Set
from urllib.parse import urlparse
from core.robots import host_key
from core.url_utils import normalize_url
from database import Database


class BrokenLinksModule:
    """Module to detect broken links in crawled pages - focused on broken resources only."""
    
    IGNORED_DOMAINS = {
        'facebook.com', 'fb.com', 'facebook.net',
        'twitter.com', 'x.com', 't.co',
        'instagram.com', 'instagr.am',
        'linkedin.com', 'lnkd.in',
        'youtube.com', 'youtu.be',
        'tiktok.com',
        'pinterest.com',
        'snapchat.com',
        'reddit.com', 'redd.it',
        'tumblr.com',
        'whatsapp.com', 'wa.me',
        'telegram.org', 't.me',
        
        'discord.com', 'discord.gg',
        'slack.com',
        'messenger.com',
        'viber.com',
        'wechat.com',
        'line.me',
        'skype.com',
        'zoom.us',
        
        'mailto:', 'tel:', 'callto:',
        'javascript:', 'data:',
        'amzn.to',  # Amazon affiliate links
        'app.box.com',  # Box file sharing
        'chromewebstore.google.com',  # Chrome Web Store
    }
    
    def __init__(self, db: Database):
        """
        Initialize the Broken Links module.
        
        Args:
            db: Database instance
        """
        self.db = db
    
    def _should_ignore_url(self, url: str) -> bool:
        """
        Check if a URL should be ignored (social media, messaging, etc.)
        
        Args:
            url: URL to check
        
        Returns:
            True if URL should be ignored, False otherwise
        """
        if url.startswith(('mailto:', 'tel:', 'sms:', 'callto:',
                           'javascript:', 'data:')):
            return True
        
        try:
            parsed = urlparse(url)
            domain = parsed.hostname or ''
            
            for ignored_domain in self.IGNORED_DOMAINS:
                if domain == ignored_domain or domain.endswith('.' + ignored_domain):
                    return True
            
            if 'facebook.com/share' in url or 'twitter.com/share' in url:
                return True
            if 'linkedin.com/share' in url or 'linkedin.com/sharing' in url:
                return True
                
        except Exception:
            pass
        
        return False

    @staticmethod
    def _on_tripped_host(normalized_url: str, tripped_hosts: Set[tuple]) -> bool:
        # resource URLs may reach the status map un-normalized when
        # normalize_url rejected them; a malformed host part must not
        # abort the analysis.
        try:
            return host_key(normalized_url) in tripped_hosts
        except (ValueError, AttributeError):
            return False

    def analyze(self, scan_id: int, crawled_pages: List[Dict],
                crawl_status: Optional[Dict] = None) -> List[Dict]:
        """
        Analyze crawled pages for broken links and resources only.

        Args:
            scan_id: Scan ID
            crawled_pages: List of crawled page results
            crawl_status: pipeline crawl summary; when the rate-limit
                circuit breaker stopped the crawl early the
                crawl_rate_limited notice says so and counts the URLs that
                were never fetched.

        Returns:
            List of broken link issues
        """
        issues = []

        url_status_map = {}
        unverifiable_urls: Set[str] = set()
        for page in crawled_pages:
            url_status_map[page['url']] = page['status']
            # Links point at the requested URL; when it redirected, the
            # broken-health of the link is the status reached at the end of
            # the chain (e.g. /old -> 301 -> /missing 404).
            requested_url = page.get('requested_url')
            if requested_url:
                url_status_map[requested_url] = page.get('final_status', page['status'])
            # Redirects to external hosts mark final_url as visited without
            # a fetch of its own; without this entry a direct link to that
            # same destination is skipped by the crawler and its status is
            # never reported.
            final_url = page.get('final_url')
            if final_url:
                url_status_map[final_url] = page.get('final_status', page['status'])

            # A 429 after the crawler's retries is not a broken link: the
            # URL could not be verified. (A 503 that survived retries is a
            # real server error and stays reported as broken.) Marking by
            # final status also catches redirects whose last hop was 429.
            if 429 in (page['status'], page.get('final_status')):
                unverifiable_urls.add(page['url'])
                if requested_url:
                    unverifiable_urls.add(requested_url)
                if final_url:
                    unverifiable_urls.add(final_url)
        
        # Hosts that tripped the rate-limit circuit breaker: once a host
        # escalates from HTTP 429 to dropping connections, its status-0
        # results during the same scan are part of the block, not proof
        # the URL is broken — treat them as unverifiable like the 429s.
        tripped_hosts: Set[tuple] = set()
        for entry in (crawl_status or {}).get('rate_limited_hosts') or []:
            parsed = urlparse(entry)
            tripped_hosts.add(
                (parsed.scheme, (parsed.hostname or '').lower(), parsed.port))

        all_resources = []
        for page in crawled_pages:
            page_url = page['url']
            resources = page.get('resources', [])
            
            for resource in resources:
                all_resources.append({
                    'url': resource['url'],
                    'type': resource['type'],
                    'source': page_url
                })
        
        # Check each resource. Crawled page URLs are normalized but resource
        # URLs are not, so normalize before the status-map lookup (and for
        # dedup); the original URL is kept for reporting.
        checked_resources: Set[str] = set()
        rate_limited_count = 0
        for resource in all_resources:
            resource_url = resource['url']
            try:
                normalized_url = normalize_url(resource_url)
            except ValueError:
                # Unparseable URL (e.g. a broken IPv6 literal): urlparse's
                # ValueError must not abort the analysis. The crawler keys
                # the failed-fetch result by the raw URL, so the status-map
                # lookup below still reports it as unreachable; if it was
                # never verified it is skipped like any unverified resource.
                normalized_url = resource_url
            
            # The crawler lists <link rel=canonical> targets as resources,
            # but reporting them here as broken_resource duplicates the
            # canonical_tags module's canonical_to_404 / canonical_chain
            # findings — leave canonical health to that module. Skipped
            # before the dedup add so a same-URL anchor is still checked.
            if resource['type'] == 'canonical':
                continue

            if normalized_url in checked_resources:
                continue
            checked_resources.add(normalized_url)

            if self._should_ignore_url(resource_url):
                continue
            
            if normalized_url in url_status_map:
                resource_status = url_status_map[normalized_url]

                if (normalized_url in unverifiable_urls
                        or resource_status == 429
                        or (resource_status == 0 and tripped_hosts
                            and self._on_tripped_host(
                                normalized_url, tripped_hosts))):
                    # The site rate-limited the verification (HTTP 429 or a
                    # tripped host's connection drop): unverifiable, not
                    # broken. Counted once for the site-level notice below.
                    rate_limited_count += 1
                    continue

                if resource_status == 0:
                    # Connection-level failure (dead domain, refused or
                    # broken TLS): the link is broken even without an
                    # HTTP status to quote.
                    description = f"Broken {resource['type']} (host unreachable)"
                    severity = 'medium'
                elif resource_status >= 400:
                    description = f"Broken {resource['type']} (HTTP {resource_status})"
                    severity = self._get_severity(resource_status)
                else:
                    continue

                issue_type = self._get_issue_type(resource['type'])
                issue = {
                    'issue_type': issue_type,
                    'url': resource_url,
                    'source_page': resource['source'],
                    'description': description,
                    'severity': severity
                }
                issues.append(issue)

                self.db.add_issue(
                    scan_id=scan_id,
                    issue_type=issue_type,
                    url=resource_url,
                    source_page=resource['source'],
                    description=description,
                    severity=severity
                )

        if rate_limited_count and crawled_pages:
            # One site-level notice instead of a per-URL issue: the host
            # throttled the crawl, so these URLs are unverified, not broken.
            scan_root = (crawled_pages[0].get('requested_url')
                         or crawled_pages[0]['url'])
            description = (
                f'{rate_limited_count} URL(s) could not be verified: the '
                f'site rate-limited the crawl with HTTP 429 responses')
            if crawl_status and not crawl_status.get('complete', True):
                unvisited = crawl_status.get('unvisited_urls', 0)
                description += (
                    f'; the crawl stopped early, leaving {unvisited} '
                    f'URL(s) unvisited. Try again later or use a different '
                    f'user agent (--user-agent)')
            issue = {
                'issue_type': 'crawl_rate_limited',
                'url': scan_root,
                'source_page': None,
                'description': description,
                'severity': 'info'
            }
            issues.append(issue)
            self.db.add_issue(
                scan_id=scan_id,
                issue_type='crawl_rate_limited',
                url=scan_root,
                source_page=None,
                description=description,
                severity='info'
            )
        return issues
    
    def _get_issue_type(self, resource_type: str) -> str:
        """
        Map resource type to issue type.
        
        Args:
            resource_type: Type of resource (anchor, image, script, link, etc.)
        
        Returns:
            Issue type string
        """
        type_mapping = {
            'anchor': 'broken_link',
            'image': 'broken_image',
            'script': 'broken_script',
            'stylesheet': 'broken_stylesheet',
            'link': 'broken_link'
        }
        return type_mapping.get(resource_type, 'broken_resource')
    
    def _get_severity(self, status_code: int) -> str:
        """
        Determine severity based on HTTP status code.
        
        Args:
            status_code: HTTP status code
        
        Returns:
            Severity level (low/medium/high)
        """
        if status_code >= 500:
            return 'high'
        elif status_code >= 400:
            return 'medium'
        else:
            return 'low'