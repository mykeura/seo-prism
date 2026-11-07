# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Regressions for the second audit round (rel casing, malformed hrefs,
robots directives, JSON-LD IRIs, SPA heuristics, H1 and URL variations)."""
import asyncio

from core.soup import page_title, soup_for
from modules.canonical_tags import CanonicalTagsModule
from modules.duplicate_content import DuplicateContentModule
from modules.hreflang import HreflangModule
from modules.meta_robots import MetaRobotsModule
from modules.meta_tags import MetaTagsModule
from modules.spa_detection import SpaDetectionModule
from modules.standard_files import StandardFilesModule
from modules.structured_data import StructuredDataModule


class FakeDB:
    def __init__(self):
        self.issues = []

    def add_issue(self, **kwargs):
        self.issues.append(kwargs)


def page(html, url='https://ex.com/'):
    return {'url': url, 'base_url': url, 'html': html, 'status': 200}


def types(module, pages, **kwargs):
    return [i['issue_type'] for i in module(FakeDB()).analyze(1, pages, **kwargs)]


def test_rel_canonical_is_case_insensitive():
    html = ('<html><head><title>T</title>'
            '<link rel="CANONICAL" href="https://ex.com/">'
            '</head><body><h1>H</h1></body></html>')
    assert 'missing_canonical' not in types(CanonicalTagsModule, [page(html)])


def test_rel_alternate_is_case_insensitive():
    html = ('<html><head><title>T</title>'
            '<link rel="canonical" href="https://ex.com/">'
            '<link rel="ALTERNATE" hreflang="en" href="https://ex.com/">'
            '</head><body><h1>H</h1></body></html>')
    assert 'hreflang_missing_self_reference' not in types(HreflangModule, [page(html)])


def test_malformed_canonical_href_is_reported():
    html = ('<html><head><title>T</title>'
            '<link rel="canonical" href="http://[bad">'
            '</head><body><h1>H</h1></body></html>')
    assert types(CanonicalTagsModule, [page(html)]) == ['canonical_invalid_href']


def test_hreflang_with_unusable_href_validates_the_code():
    html = ('<html><head><title>T</title>'
            '<link rel="alternate" hreflang="zzzz" href="">'
            '</head><body><h1>H</h1></body></html>')
    found = types(HreflangModule, [page(html)])
    assert 'hreflang_invalid_code' in found
    assert 'hreflang_missing_self_reference' not in found


def test_meta_robots_accepts_space_separated_directives():
    html = ('<html><head><title>T</title>'
            '<meta name="robots" content="noindex nofollow">'
            '</head><body><h1>H</h1></body></html>')
    found = types(MetaRobotsModule, [page(html)])
    assert 'meta_robots_noindex' in found
    assert 'meta_robots_nofollow' in found


def test_meta_robots_reads_googlebot():
    html = ('<html><head><title>T</title>'
            '<meta name="googlebot" content="noindex">'
            '</head><body><h1>H</h1></body></html>')
    assert 'meta_robots_noindex' in types(MetaRobotsModule, [page(html)])


def test_json_ld_iri_and_curie_types_are_recognised():
    for raw in ('"https://schema.org/Product"', '"schema:Product"', '"Product"'):
        html = ('<html><head><title>T</title>'
                '<script type="application/ld+json">'
                '{"@context":"https://schema.org","@type":' + raw + ',"name":"X"}'
                '</script></head><body><h1>H</h1></body></html>')
        assert 'json_ld_unknown_type' not in types(StructuredDataModule, [page(html)])


def test_ssr_page_with_text_is_not_js_rendered():
    html = ('<html><head><title>T</title></head><body>'
            '<noscript>Please enable JavaScript</noscript>'
            '<div id="app"></div>'
            '<p>' + ('real server-rendered content ' * 40) + '</p>'
            '<script>window.__NEXT_DATA__ = {}</script>'
            '</body></html>')
    module = SpaDetectionModule(FakeDB())
    assert module._looks_js_rendered(html) is False
    assert 'spa_detected' not in types(SpaDetectionModule, [page(html)], base_url='https://ex.com/')


def test_empty_h1_is_reported():
    html = '<html><head><title>T</title></head><body><h1></h1></body></html>'
    assert 'empty_h1' in types(MetaTagsModule, [page(html)])


def test_default_port_self_canonical_is_not_a_variation():
    html = ('<html><head><title>T</title>'
            '<link rel="canonical" href="https://ex.com:443/">'
            '</head><body><h1>H</h1></body></html>')
    assert types(CanonicalTagsModule, [page(html)]) == []


def test_cross_domain_scheme_difference_is_not_a_variation():
    html = ('<html><head><title>T</title>'
            '<link rel="canonical" href="http://other.com/">'
            '</head><body><h1>H</h1></body></html>')
    assert 'canonical_url_variation' not in types(CanonicalTagsModule, [page(html)])


def test_title_duplicates_ignore_case_and_internal_whitespace():
    pages = [
        page('<html><head><title>My Page</title></head><body>A</body></html>',
             'https://ex.com/a'),
        page('<html><head><title>my  page</title></head><body>B</body></html>',
             'https://ex.com/b'),
    ]
    assert len([i for i in types(DuplicateContentModule, pages)
                if i == 'duplicate_title']) == 2


def test_multitype_microdata_keeps_the_documented_tradeoff():
    """An unlisted extra token is tolerated once one token is a known type."""
    def found(itemtype):
        html = (f'<html><head><title>T</title></head><body>'
                f'<div itemscope itemtype="{itemtype}"></div></body></html>')
        return types(StructuredDataModule, [page(html)])

    assert 'microdata_unknown_type' not in found('https://schema.org/Thing Product')
    assert 'microdata_unknown_type' in found('https://schema.org/TotallyFake')


def test_page_title_ignores_embedded_and_fallback_titles():
    assert page_title(soup_for(page(
        '<html><head><title>Real</title></head><body>'
        '<svg><title>Shape</title></svg></body></html>'))) == 'Real'
    assert page_title(soup_for(page(
        '<html><body><iframe><title>Fallback</title></iframe></body></html>'))) == ''
    assert page_title(soup_for(page(
        '<html><body><title>Late but real</title></body></html>'))) == 'Late but real'


def test_hreflang_relative_href_and_uppercase_code():
    html = ('<html><head><title>T</title>'
            '<link rel="canonical" href="https://ex.com/">'
            '<link rel="alternate" hreflang="EN" href="/">'
            '</head><body><h1>H</h1></body></html>')
    found = [i['issue_type'] for i in HreflangModule(FakeDB()).analyze(1, [page(html)])]
    assert 'hreflang_missing_self_reference' not in found
    assert 'hreflang_invalid_code' not in found


def test_canonical_with_unreachable_target_is_reported():
    pages = [
        page('<html><head><title>T</title>'
             '<link rel="canonical" href="https://dead.example/page">'
             '</head><body><h1>H</h1></body></html>'),
        {'url': 'https://dead.example/page', 'status': 0, 'html': None},
    ]
    found = [i['issue_type'] for i in CanonicalTagsModule(FakeDB()).analyze(1, pages)]
    assert found == ['canonical_unreachable']


class _Resp:
    def __init__(self, status, content_type):
        self.status = status
        self.headers = {'Content-Type': content_type}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Session:
    def __init__(self, status=200, content_type='text/html; charset=utf-8'):
        self.status = status
        self.content_type = content_type

    def head(self, *args, **kwargs):
        return _Resp(self.status, self.content_type)

    def get(self, *args, **kwargs):
        return _Resp(self.status, self.content_type)


def test_standard_files_rejects_an_html_shell_answering_200():
    module = StandardFilesModule(FakeDB())
    url = 'https://ex.com/robots.txt'
    assert asyncio.run(module._check_file_with_fallback(_Session(), url)) is False
    assert asyncio.run(module._check_file_with_fallback(
        _Session(content_type='text/plain; charset=utf-8'), url)) is True
