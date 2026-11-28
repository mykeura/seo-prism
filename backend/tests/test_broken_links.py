# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""
Unit tests for broken_links module.
"""
import pytest
from modules.broken_links import BrokenLinksModule


class TestBrokenLinksModule:
    """Tests for BrokenLinksModule class."""
    
    def test_should_ignore_url_social_media(self):
        """Test ignoring social media URLs."""
        module = BrokenLinksModule(None)
        
        assert module._should_ignore_url('https://facebook.com/share') is True
        assert module._should_ignore_url('https://twitter.com/intent') is True
        assert module._should_ignore_url('https://instagram.com/p/xyz') is True
        assert module._should_ignore_url('https://linkedin.com/sharing') is True
    
    def test_should_ignore_url_messaging(self):
        """Test ignoring messaging service URLs."""
        module = BrokenLinksModule(None)
        
        assert module._should_ignore_url('mailto:test@example.com') is True
        assert module._should_ignore_url('tel:+1234567890') is True
        assert module._should_ignore_url('https://wa.me/1234567890') is True
        assert module._should_ignore_url('https://t.me/username') is True
        assert module._should_ignore_url('https://discord.gg/invite') is True
    
    def test_should_ignore_url_protocols(self):
        """Test ignoring protocol-based URLs."""
        module = BrokenLinksModule(None)
        
        assert module._should_ignore_url('javascript:void(0)') is True
        assert module._should_ignore_url('data:text/plain,hello') is True
        assert module._should_ignore_url('callto:+1234567890') is True
    
    def test_should_not_ignore_valid_url(self):
        """Test not ignoring valid URLs."""
        module = BrokenLinksModule(None)
        
        assert module._should_ignore_url('https://example.com/page') is False
        assert module._should_ignore_url('http://example.com/resource') is False
        assert module._should_ignore_url('https://subdomain.example.com/path') is False
    
    def test_analyze_with_broken_links(self, temp_db, sample_scan_id):
        """Test analyzing pages with broken links."""
        module = BrokenLinksModule(temp_db)
        
        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [
                    {'url': 'https://example.com/page', 'type': 'anchor'},
                    {'url': 'https://example.com/broken', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/page',
                'status': 200,
                'html': '<html><body>Page</body></html>',
                'resources': []
            },
            {
                'url': 'https://example.com/broken',
                'status': 404,
                'html': None,
                'resources': []
            }
        ]
        
        issues = module.analyze(sample_scan_id, crawled_pages)
        
        assert len(issues) == 1
        assert issues[0]['issue_type'] == 'broken_link'
        assert issues[0]['url'] == 'https://example.com/broken'
        assert issues[0]['severity'] == 'medium'
    
    def test_analyze_with_no_broken_links(self, temp_db, sample_scan_id):
        """Test analyzing pages with no broken links."""
        module = BrokenLinksModule(temp_db)
        
        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [
                    {'url': 'https://example.com/page', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/page',
                'status': 200,
                'html': '<html><body>Page</body></html>',
                'resources': []
            }
        ]
        
        issues = module.analyze(sample_scan_id, crawled_pages)
        
        assert len(issues) == 0
    
    def test_analyze_with_ignored_urls(self, temp_db, sample_scan_id):
        """Test that ignored URLs are not reported as broken."""
        module = BrokenLinksModule(temp_db)
        
        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [
                    {'url': 'https://example.com/page', 'type': 'anchor'},
                    {'url': 'https://facebook.com/share', 'type': 'anchor'},
                    {'url': 'mailto:test@example.com', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/page',
                'status': 200,
                'html': '<html><body>Page</body></html>',
                'resources': []
            }
        ]
        
        issues = module.analyze(sample_scan_id, crawled_pages)
        
        assert len(issues) == 0
    
    def test_get_issue_type(self):
        """Test mapping resource types to issue types."""
        module = BrokenLinksModule(None)
        
        assert module._get_issue_type('anchor') == 'broken_link'
        assert module._get_issue_type('image') == 'broken_image'
        assert module._get_issue_type('script') == 'broken_script'
        assert module._get_issue_type('stylesheet') == 'broken_stylesheet'
        assert module._get_issue_type('link') == 'broken_link'
        assert module._get_issue_type('unknown') == 'broken_resource'
    
    def test_get_severity(self):
        """Test determining severity based on status code."""
        module = BrokenLinksModule(None)
        
        assert module._get_severity(500) == 'high'
        assert module._get_severity(503) == 'high'
        assert module._get_severity(404) == 'medium'
        assert module._get_severity(403) == 'medium'
        assert module._get_severity(400) == 'medium'
        assert module._get_severity(200) == 'low'
        assert module._get_severity(301) == 'low'
    
    def test_analyze_with_server_error(self, temp_db, sample_scan_id):
        """Test analyzing pages with server errors (5xx)."""
        module = BrokenLinksModule(temp_db)
        
        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [
                    {'url': 'https://example.com/error', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/error',
                'status': 500,
                'html': None,
                'resources': []
            }
        ]
        
        issues = module.analyze(sample_scan_id, crawled_pages)
        
        assert len(issues) == 1
        assert issues[0]['severity'] == 'high'
    
    def test_analyze_prevents_duplicate_reporting(self, temp_db, sample_scan_id):
        """Test that same broken resource is not reported multiple times."""
        module = BrokenLinksModule(temp_db)
        
        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [
                    {'url': 'https://example.com/broken', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/page2',
                'status': 200,
                'html': '<html><body>Page 2</body></html>',
                'resources': [
                    {'url': 'https://example.com/broken', 'type': 'anchor'}
                ]
            },
            {
                'url': 'https://example.com/broken',
                'status': 404,
                'html': None,
                'resources': []
            }
        ]
        
        issues = module.analyze(sample_scan_id, crawled_pages)
        
        assert len(issues) == 1
        assert issues[0]['url'] == 'https://example.com/broken'

class TestNormalizedResourceLookup:
    """Regression: homepage resources must match normalized page statuses."""

    def test_broken_homepage_link_with_trailing_slash(self, temp_db, sample_scan_id):
        """A '/' link resolves to 'https://example.com/' while the crawler
        stored 'https://example.com' — the status lookup must still match."""
        module = BrokenLinksModule(temp_db)

        crawled_pages = [
            {
                'url': 'https://example.com',  # normalized root, stored by crawler
                'status': 404,
                'html': None,
                'links': [],
                'resources': []
            },
            {
                'url': 'https://example.com/child',
                'status': 200,
                'html': '<html><a href="/">home</a></html>',
                'links': [],
                'resources': [
                    {'url': 'https://example.com/', 'type': 'anchor', 'source': 'https://example.com/child'}
                ]
            }
        ]

        issues = module.analyze(sample_scan_id, crawled_pages)

        assert len(issues) == 1
        assert issues[0]['issue_type'] == 'broken_link'
        assert issues[0]['url'] == 'https://example.com/'

    def test_working_homepage_link_with_trailing_slash(self, temp_db, sample_scan_id):
        """Same shape but status 200 must not produce an issue."""
        module = BrokenLinksModule(temp_db)

        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><a href="/child">c</a></html>',
                'links': [],
                'resources': []
            },
            {
                'url': 'https://example.com/child',
                'status': 200,
                'html': '<html><a href="/">home</a></html>',
                'links': [],
                'resources': [
                    {'url': 'https://example.com/', 'type': 'anchor', 'source': 'https://example.com/child'}
                ]
            }
        ]

        issues = module.analyze(sample_scan_id, crawled_pages)

        assert len(issues) == 0

class TestRateLimitedResources:
    """A 429 is an unverifiable URL, not a broken link (SF behaviour)."""

    def test_429_produces_one_site_level_notice(
            self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)

        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html></html>',
                'resources': [
                    {'url': 'https://example.com/a', 'type': 'anchor'},
                    {'url': 'https://example.com/b', 'type': 'anchor'},
                ],
            },
            {'url': 'https://example.com/a', 'status': 429,
             'resources': [], 'rate_limited': True},
            {'url': 'https://example.com/b', 'status': 429,
             'resources': [], 'rate_limited': True},
        ]

        issues = module.analyze(sample_scan_id, crawled_pages)

        # No per-URL broken_link issues for the throttled URLs.
        assert not [i for i in issues if i['issue_type'] == 'broken_link']
        limited = [i for i in issues if i['issue_type'] == 'crawl_rate_limited']
        assert len(limited) == 1
        assert limited[0]['severity'] == 'info'
        assert '2' in limited[0]['description']

    def test_503_stays_a_broken_link(self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)

        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html></html>',
                'resources': [
                    {'url': 'https://example.com/dead', 'type': 'anchor'},
                ],
            },
            {'url': 'https://example.com/dead', 'status': 503,
             'resources': [], 'rate_limited': True},
        ]

        issues = module.analyze(sample_scan_id, crawled_pages)

        broken = [i for i in issues if i['issue_type'] == 'broken_link']
        assert len(broken) == 1
        assert '503' in broken[0]['description']
        assert not [i for i in issues
                    if i['issue_type'] == 'crawl_rate_limited']

    def test_404_still_reports_as_broken(self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)

        crawled_pages = [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html></html>',
                'resources': [
                    {'url': 'https://example.com/missing', 'type': 'anchor'},
                ],
            },
            {'url': 'https://example.com/missing', 'status': 404,
             'resources': []},
        ]

        issues = module.analyze(sample_scan_id, crawled_pages)

        assert [i for i in issues if i['issue_type'] == 'broken_link']


class TestTrippedHostUnreachable:
    """Status-0 results on a host that tripped the rate-limit circuit
    breaker are unverifiable (connection drops are part of the block),
    not broken links."""

    TRIPPED = {'complete': False, 'stopped_reason': 'rate_limited',
               'rate_limited_hosts': ['https://example.com:443'],
               'unvisited_urls': 3}

    def _pages(self, *extra):
        root = {
            'url': 'https://example.com',
            'status': 200,
            'html': '<html></html>',
            'resources': [
                {'url': 'https://example.com/gone', 'type': 'anchor'},
                {'url': 'https://other.test/gone', 'type': 'anchor'},
            ],
        }
        return [root, *extra]

    def test_status_0_on_tripped_host_is_unverifiable(
            self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)
        pages = self._pages(
            {'url': 'https://example.com/gone', 'status': 0,
             'resources': []},
            {'url': 'https://other.test/gone', 'status': 0,
             'resources': []},
        )

        issues = module.analyze(sample_scan_id, pages,
                                crawl_status=self.TRIPPED)

        broken = [i for i in issues if i['issue_type'] == 'broken_link']
        assert [i['url'] for i in broken] == ['https://other.test/gone']
        limited = [i for i in issues
                   if i['issue_type'] == 'crawl_rate_limited']
        assert len(limited) == 1
        assert '1 URL(s)' in limited[0]['description']
        assert '3 URL(s) unvisited' in limited[0]['description']

    def test_status_0_without_trip_still_reports_broken(
            self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)
        pages = self._pages(
            {'url': 'https://example.com/gone', 'status': 0,
             'resources': []},
        )

        issues = module.analyze(sample_scan_id, pages)

        broken = [i for i in issues if i['issue_type'] == 'broken_link']
        assert len(broken) == 1
        assert 'host unreachable' in broken[0]['description']

    def test_sms_link_is_ignored(self):
        module = BrokenLinksModule(None)
        assert module._should_ignore_url('sms:786-973-3380') is True


class TestRateLimitedHostsMatching:
    """rate_limited_hosts entries are URL origins; IPv6 literals, implicit
    ports and malformed entries must not break or weaken the matching."""

    def test_format_host_key_brackets_ipv6(self):
        from core.robots import format_host_key
        assert format_host_key(('http', '::1', 80)) == 'http://[::1]:80'
        assert format_host_key(('https', 'example.com', 443)) == \
            'https://example.com:443'

    @staticmethod
    def _pages_with_dead_resource(resource_url):
        return [
            {
                'url': 'https://example.com',
                'status': 200,
                'html': '<html><body>Content</body></html>',
                'resources': [{'url': resource_url, 'type': 'anchor'}],
            },
            {
                'url': resource_url,
                'status': 0,
                'html': None,
                'resources': [],
                'error': 'Connection refused',
            },
        ]

    def test_ipv6_tripped_host_marks_unverifiable(
            self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)
        pages = self._pages_with_dead_resource('http://[::1]/gone')

        issues = module.analyze(
            sample_scan_id, pages,
            crawl_status={'rate_limited_hosts': ['http://[::1]:80']})

        assert not [i for i in issues if 'gone' in i['url']]

    def test_implicit_port_tripped_host_matches(
            self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)
        pages = self._pages_with_dead_resource('https://example.com/gone')

        issues = module.analyze(
            sample_scan_id, pages,
            crawl_status={'rate_limited_hosts': ['https://example.com']})

        assert not [i for i in issues if 'gone' in i['url']]

    def test_malformed_entry_does_not_crash(self, temp_db, sample_scan_id):
        module = BrokenLinksModule(temp_db)
        pages = self._pages_with_dead_resource('https://example.com/gone')

        issues = module.analyze(
            sample_scan_id, pages,
            crawl_status={'rate_limited_hosts': ['http://::1:80']})

        assert [i for i in issues if 'gone' in i['url']]
