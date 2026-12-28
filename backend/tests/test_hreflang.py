# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""
Unit tests for hreflang module.
"""
import pytest
from modules.hreflang import HreflangModule


class TestHreflangModule:
    """Tests for HreflangModule class."""
    
    def test_analyze_missing_self_reference(self, temp_db, sample_scan_id):
        """Test detecting missing self-referencing hreflang."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="es" href="https://example.com/es">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) >= 1
        missing_self = [i for i in issues if i['issue_type'] == 'hreflang_missing_self_reference']
        assert len(missing_self) >= 1
    
    def test_analyze_valid_self_reference(self, temp_db, sample_scan_id):
        """Test that valid self-reference is not flagged."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="es" href="https://example.com/es">
                <link rel="alternate" hreflang="x-default" href="https://example.com">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        missing_self = [i for i in issues if i['issue_type'] == 'hreflang_missing_self_reference']
        assert len(missing_self) == 0
    
    def test_analyze_missing_x_default(self, temp_db, sample_scan_id):
        """Test detecting missing x-default hreflang."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="es" href="https://example.com/es">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) >= 1
        missing_x_default = [i for i in issues if i['issue_type'] == 'hreflang_missing_x_default']
        assert len(missing_x_default) >= 1
    
    def test_analyze_duplicate_codes(self, temp_db, sample_scan_id):
        """Test detecting duplicate hreflang codes."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="en" href="https://example.com/en-us">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) >= 1
        duplicate_codes = [i for i in issues if i['issue_type'] == 'hreflang_duplicate_code']
        assert len(duplicate_codes) >= 1
    
    def test_analyze_invalid_codes(self, temp_db, sample_scan_id):
        """Test detecting invalid hreflang codes."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="invalid" href="https://example.com/invalid">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) >= 1
        invalid_codes = [i for i in issues if i['issue_type'] == 'hreflang_invalid_code']
        assert len(invalid_codes) >= 1
    
    def test_analyze_valid_codes(self, temp_db, sample_scan_id):
        """Test that valid codes are not flagged."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="es" href="https://example.com/es">
                <link rel="alternate" hreflang="fr" href="https://example.com/fr">
                <link rel="alternate" hreflang="x-default" href="https://example.com">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        invalid_codes = [i for i in issues if i['issue_type'] == 'hreflang_invalid_code']
        assert len(invalid_codes) == 0
    
    def test_analyze_no_hreflang_tags(self, temp_db, sample_scan_id):
        """Test that pages without hreflang don't generate issues."""
        module = HreflangModule(temp_db)
        
        html = '<html><head><title>Page</title></head><body>Content</body></html>'
        pages = [{'url': 'https://example.com', 'html': html}]
        
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) == 0
    
    def test_analyze_missing_return_link(self, temp_db, sample_scan_id):
        """Test detecting missing return links."""
        module = HreflangModule(temp_db)
        
        html1 = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="es" href="https://example.com/es">
            </head>
            <body>Content</body>
        </html>
        '''
        
        html2 = '''
        <html>
            <head>
                <link rel="alternate" hreflang="es" href="https://example.com/es">
                <!-- Missing return link to en -->
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [
            {'url': 'https://example.com/en', 'html': html1},
            {'url': 'https://example.com/es', 'html': html2}
        ]
        
        issues = module.analyze(sample_scan_id, pages)
        
        missing_return = [i for i in issues if i['issue_type'] == 'hreflang_missing_return_link']
        assert len(missing_return) >= 1
    
    def test_analyze_missing_canonical(self, temp_db, sample_scan_id):
        """Test detecting missing canonical when hreflang is present."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <!-- No canonical tag -->
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) >= 1
        missing_canonical = [i for i in issues if i['issue_type'] == 'hreflang_missing_canonical']
        assert len(missing_canonical) >= 1
    
    def test_analyze_valid_with_canonical(self, temp_db, sample_scan_id):
        """Test that hreflang with canonical is valid."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="canonical" href="https://example.com">
                <link rel="alternate" hreflang="en" href="https://example.com/en">
                <link rel="alternate" hreflang="x-default" href="https://example.com">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        missing_canonical = [i for i in issues if i['issue_type'] == 'hreflang_missing_canonical']
        assert len(missing_canonical) == 0
    
    def test_analyze_region_codes(self, temp_db, sample_scan_id):
        """Test that region codes (en-US, es-ES) are valid."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="en-US" href="https://example.com/en-us">
                <link rel="alternate" hreflang="es-ES" href="https://example.com/es-es">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        invalid_codes = [i for i in issues if i['issue_type'] == 'hreflang_invalid_code']
        assert len(invalid_codes) == 0
    
    def test_analyze_page_without_html(self, temp_db, sample_scan_id):
        """Test analyzing pages without HTML content."""
        module = HreflangModule(temp_db)
        
        pages = [
            {'url': 'https://example.com', 'html': None},
            {'url': 'https://example.com/page2'}
        ]
        
        issues = module.analyze(sample_scan_id, pages)
        
        assert len(issues) == 0
    
    def test_severity_levels(self, temp_db, sample_scan_id):
        """Test that correct severity levels are assigned."""
        module = HreflangModule(temp_db)
        
        html = '''
        <html>
            <head>
                <link rel="alternate" hreflang="invalid" href="https://example.com/invalid">
            </head>
            <body>Content</body>
        </html>
        '''
        
        pages = [{'url': 'https://example.com', 'html': html}]
        issues = module.analyze(sample_scan_id, pages)
        
        invalid_issues = [i for i in issues if i['issue_type'] == 'hreflang_invalid_code']
        assert all(issue['severity'] == 'high' for issue in invalid_issues)


class TestBcp47Validation:
    """Valid BCP-47 tags must not be flagged just because they are uncommon."""

    @pytest.mark.parametrize('code', [
        'ca-ES', 'gl-ES', 'eu-ES', 'nb-NO', 'nn-NO', 'is-IS', 'ga-IE',
        'cy-GB', 'fil-PH', 'zh-Hant', 'es-419', 'en-GB', 'de-CH-1901',
        'x-default', 'X-DEFAULT', 'i-klingon', 'sh',
    ])
    def test_valid_codes_are_not_flagged(self, code):
        module = HreflangModule(None)

        issues = module._check_invalid_codes(
            'https://example.com', [{'hreflang': code, 'href': 'https://example.com'}])

        assert issues == []

    @pytest.mark.parametrize('code', [
        'invalid', 'english', 'en_US', 'xx', 'en-', 'en--US', '123',
    ])
    def test_malformed_codes_are_flagged(self, code):
        module = HreflangModule(None)

        issues = module._check_invalid_codes(
            'https://example.com', [{'hreflang': code, 'href': 'https://example.com'}])

        assert len(issues) == 1
        assert issues[0]['issue_type'] == 'hreflang_invalid_code'
        assert issues[0]['severity'] == 'high'


def _localized_page(url, annotations):
    tags = ''.join(f'<link rel="alternate" hreflang="{code}" href="{href}">'
                   for code, href in annotations)
    return {'url': url, 'html': f'<html><head>{tags}<link rel="canonical" href="{url}"></head></html>'}


def _return_issues(db, scan_id, pages):
    return [issue for issue in HreflangModule(db).analyze(scan_id, pages)
            if issue['issue_type'] == 'hreflang_missing_return_link']


@pytest.mark.parametrize('fallback_first', [True, False])
def test_language_return_link_is_not_dependent_on_x_default_order(
        temp_db, sample_scan_id, fallback_first):
    en = 'https://example.com/en/'
    es = 'https://example.com/es/'
    en_annotations = [('en', en), ('x-default', en), ('es', es)]
    if fallback_first:
        en_annotations[:2] = reversed(en_annotations[:2])
    pages = [
        _localized_page(en, en_annotations),
        _localized_page(es, [('es', es), ('EN', en)]),
    ]
    assert _return_issues(temp_db, sample_scan_id, pages) == []


@pytest.mark.parametrize('return_annotations', [
    [('x-default', 'https://example.com/en/')],
    [('en', 'https://example.com/wrong/')],
])
def test_x_default_or_wrong_url_does_not_replace_real_language_return(
        temp_db, sample_scan_id, return_annotations):
    en = 'https://example.com/en/'
    es = 'https://example.com/es/'
    pages = [
        _localized_page(en, [('x-default', en), ('en', en), ('es', es)]),
        _localized_page(es, [('es', es)] + return_annotations),
    ]
    issues = _return_issues(temp_db, sample_scan_id, pages)
    assert len(issues) == 1
    assert issues[0]['url'] == en
    assert 'hreflang="en"' in issues[0]['description']


def test_x_default_only_selector_can_receive_a_valid_return_link(temp_db, sample_scan_id):
    selector = 'https://example.com/'
    en = 'https://example.com/en/'
    pages = [
        _localized_page(selector, [('x-default', selector), ('en', en)]),
        _localized_page(en, [('en', en), ('x-default', selector)]),
    ]
    assert _return_issues(temp_db, sample_scan_id, pages) == []



@pytest.mark.parametrize('site_size', [40, 80, 160])
def test_hreflang_index_traverses_each_html_page_once(
        temp_db, sample_scan_id, monkeypatch, site_size):
    from modules import hreflang
    original = hreflang.soup_for
    calls = []

    def track(page):
        calls.append(page['url'])
        return original(page)

    monkeypatch.setattr(hreflang, 'soup_for', track)
    pages = []
    for i in range(site_size):
        url = f'https://example.com/{i}/'
        neighbor = f'https://example.com/{i ^ 1}/'
        code, other = ('en', 'es') if i % 2 == 0 else ('es', 'en')
        pages.append(_localized_page(
            url, [(code, url), (other, neighbor), ('x-default', url)]))
    issues = HreflangModule(temp_db).analyze(sample_scan_id, pages)
    assert issues == []
    assert len(calls) == site_size
    assert set(calls) == {page['url'] for page in pages}


def test_index_keeps_targets_without_tags_and_uses_target_effective_base(
        temp_db, sample_scan_id):
    en = 'https://example.com/en/'
    es = 'https://example.com/es/'
    source = _localized_page(en, [('en', en), ('es', es)])
    missing = {'url': es, 'html': '<html><head><title>Spanish</title></head></html>'}
    module = HreflangModule(temp_db)
    first = [i for i in module.analyze(sample_scan_id, [source, missing])
             if i['issue_type'] == 'hreflang_missing_return_link']
    assert len(first) == 1
    assert first[0]['url'] == en

    # The same module object must rebuild its index per scan. Resolve the
    # target's relative return annotation against its own effective base.
    translated = _localized_page(es, [('es', './'), ('EN', '../en/')])
    translated['base_url'] = es
    second = [i for i in module.analyze(sample_scan_id, [source, translated])
              if i['issue_type'] == 'hreflang_missing_return_link']
    assert second == []
