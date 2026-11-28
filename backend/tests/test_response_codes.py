# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Unit tests for the response_codes site-level module."""

from modules.response_codes import ResponseCodesModule


def _linking_page(url='https://example.com', links=('https://example.com/old',)):
    return {
        'url': url,
        'status': 200,
        'html': '<html></html>',
        'resources': [{'url': link, 'type': 'anchor'} for link in links],
    }


class TestInternalRedirect:
    def test_redirecting_url_reports_once(self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [
            _linking_page(),
            _linking_page('https://example.com/other'),
            {
                'url': 'https://example.com/old',
                'status': 301,
                'html': None,
                'resources': [],
                'is_redirect': True,
                'requested_url': 'https://example.com/old',
                'final_url': 'https://example.com/new',
                'redirect_status': 301,
                'final_status': 200,
            },
        ]

        issues = module.analyze(sample_scan_id, pages, 'https://example.com')

        redirects = [i for i in issues
                     if i['issue_type'] == 'internal_redirect']
        assert len(redirects) == 1
        issue = redirects[0]
        assert issue['url'] == 'https://example.com/old'
        assert issue['source_page'] == 'https://example.com'
        assert issue['severity'] == 'low'
        assert '301' in issue['description']
        assert 'https://example.com/new' in issue['description']
        assert '2 pages' in issue['description']

    def test_scan_root_redirect_is_not_an_issue(
            self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [{
            'url': 'https://example.com',
            'status': 301,
            'html': None,
            'resources': [],
            'is_redirect': True,
            'requested_url': 'https://example.com',
            'final_url': 'https://example.com/home',
            'redirect_status': 301,
            'final_status': 200,
        }]

        issues = module.analyze(sample_scan_id, pages, 'https://example.com')

        assert not [i for i in issues
                    if i['issue_type'] == 'internal_redirect']

    def test_direct_200_page_is_not_a_redirect(
            self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        issues = module.analyze(
            sample_scan_id, [_linking_page()], 'https://example.com')

        assert not [i for i in issues
                    if i['issue_type'] == 'internal_redirect']


class TestBlockedByRobots:
    def test_skipped_urls_report_with_source(
            self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        issues = module.analyze(
            sample_scan_id, [_linking_page()], 'https://example.com',
            robots_skipped={
                'https://example.com/collections/x?sort_by=price':
                    'https://example.com',
            })

        blocked = [i for i in issues
                   if i['issue_type'] == 'blocked_by_robots']
        assert len(blocked) == 1
        assert blocked[0]['severity'] == 'low'
        assert blocked[0]['source_page'] == 'https://example.com'

    def test_no_skipped_urls_no_issues(self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        issues = module.analyze(
            sample_scan_id, [_linking_page()], 'https://example.com')

        assert not [i for i in issues
                    if i['issue_type'] == 'blocked_by_robots']


class TestInsecureHttpLink:
    def test_http_reference_on_https_site(self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [
            _linking_page(
                'https://example.com',
                ('http://example.com/asset', 'https://example.com/ok')),
        ]

        issues = module.analyze(sample_scan_id, pages, 'https://example.com')

        insecure = [i for i in issues
                    if i['issue_type'] == 'insecure_http_link']
        assert len(insecure) == 1
        assert insecure[0]['url'] == 'http://example.com/asset'
        assert insecure[0]['severity'] == 'medium'
        assert insecure[0]['source_page'] == 'https://example.com'

    def test_http_site_reports_nothing(self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [
            _linking_page('http://example.com', ('http://example.com/x',)),
        ]

        issues = module.analyze(sample_scan_id, pages, 'http://example.com')

        assert not [i for i in issues
                    if i['issue_type'] == 'insecure_http_link']

    def test_external_http_reference_is_not_internal(
            self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [
            _linking_page('https://example.com',
                          ('http://cdn.other.com/lib.js',)),
        ]

        issues = module.analyze(sample_scan_id, pages, 'https://example.com')

        assert not [i for i in issues
                    if i['issue_type'] == 'insecure_http_link']


class TestInsecureHttpLinkCaseInsensitive:
    def test_uppercase_scheme_still_detected(self, temp_db, sample_scan_id):
        module = ResponseCodesModule(temp_db)

        pages = [
            _linking_page('https://example.com', ('HTTP://example.com/page',)),
        ]

        issues = module.analyze(sample_scan_id, pages, 'https://example.com')

        insecure = [i for i in issues
                    if i['issue_type'] == 'insecure_http_link']
        assert len(insecure) == 1
        assert insecure[0]['url'] == 'HTTP://example.com/page'
